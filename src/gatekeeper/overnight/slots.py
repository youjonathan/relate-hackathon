"""What helpers may use of this laptop (switch `laptop_slots`, docs/overnight.md, "This laptop's limits").

The laptop's owner sets four numbers, kept in `<kit home>/overnight/laptop.json` (`all-nighter laptop`):

    helpers     helpers at once (1 to 4, default 2): a run never has more running than this, whatever `--helpers` says
    browsers    helpers that may run a test browser or a server at once (default 2)
    test_runs   full test runs at once (default 1): a merge's test command and a helper's own full test run
    load_line   the load line, as the one-minute load average per core (default 1.5): over it the laptop takes nothing new

A slot is an exclusive `flock` on one file under `<kit home>/overnight/slots/` (`browser-<k>.lock`, `test-<k>.lock`). The
kernel frees it when its holder ends, a crash too, so a slot is never left taken. A taker that finds every slot taken waits
with one blocking wait (`threading.Event.wait`): one thread per slot file blocks in `flock` and the first to get its file wakes
the taker; the others let theirs go as soon as they get it. Nothing sleeps and looks again.

Helpers take a slot through `all-nighter slot browser|test --home HOME -- COMMAND` (the prompt tells them): it waits for a
slot, runs the command with no display and the usual headless settings, and frees the slot when the command ends. The runner
takes a test slot itself around each merge's test command.

`clean_leftovers` runs when a runner starts: for each earlier run of this kit home whose runner is gone without a stop time
(it crashed or was killed), it stops what that run's helpers left running (by process group, with the same guards as the end
of a helper) and removes each of its worktrees that has no uncommitted changes and whose branch is merged; everything else is
listed, never removed."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .. import oscompat

SWITCH = "laptop_slots"
FILE = "laptop.json"
DEFAULTS = {"helpers": 2, "browsers": 2, "test_runs": 1, "load_line": 1.5}
LIMITS = {"helpers": (1, 4), "browsers": (1, 8), "test_runs": (1, 4)}
LOAD_MAX = 64.0
KINDS = {"browser": "browsers", "test": "test_runs"}
LOAD_ENV = "RELATE_TEST_LOAD"   # tests only: a stand-in load reading, per core
LEFTOVERS = "leftovers.json"    # in the new run's folder: what `clean_leftovers` did and listed
CLEANED = "cleaned.json"        # in the crashed run's folder: written once its clean-up is done, so it is done once
TERM_WAIT = 10.0                # seconds a crashed run's leftover processes get after SIGTERM before SIGKILL
KILL_WAIT = 5.0                 # seconds they get after SIGKILL to be gone
QUIET_SECONDS = 150             # a crashed run's heartbeat is at least this old (the heartbeat comes every 30 seconds)

# a command that would show a browser window: refused by `slot` (the helper is told to start browsers headless)
HEADED_WORDS = ("--headed", "--headless=false", "--headless=0", "headless=false", "headless: false", "headless:false",
                "headless=0", "--debug", "--ui", "show-report", "--open", "pwdebug")
# taken out of a slot command's environment: with no display a browser cannot open a window, and no debug mode opens one
NO_WINDOW_UNSET = ("DISPLAY", "WAYLAND_DISPLAY", "PWDEBUG", "HEADED")
NO_WINDOW_SET = {"HEADLESS": "1", "CI": "1", "BROWSER": "none"}


class SlotError(Exception):
    """One plain line."""


def is_on(copy_dir=None) -> bool:
    from .. import switches
    return switches.is_on(SWITCH, copy_dir)


# ---- the settings ----------------------------------------------------------------------------

def settings_path(home) -> Path:
    return Path(home) / "overnight" / FILE


def _valid(key: str, value):
    if key == "load_line":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (0 < float(value) <= LOAD_MAX):
            return None
        return float(value)
    low, high = LIMITS[key]
    if isinstance(value, bool) or not isinstance(value, int) or not (low <= value <= high):
        return None
    return value


def read_settings(home) -> dict:
    """The laptop's four numbers: the saved ones that are valid, the defaults for the rest."""
    out = dict(DEFAULTS)
    try:
        saved = json.loads(settings_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = None
    if isinstance(saved, dict):
        for key in DEFAULTS:
            value = _valid(key, saved.get(key))
            if value is not None:
                out[key] = value
    return out


def owner_set(home) -> set[str]:
    """The names whose value the owner saved (valid ones only): a saved `helpers` is the most any run may have; unsaved,
    a run's `--helpers` stands as it always has (its default is then 2)."""
    try:
        saved = json.loads(settings_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {key for key in DEFAULTS if isinstance(saved, dict) and _valid(key, saved.get(key)) is not None}


def write_settings(home, changes: dict) -> dict:
    """Saves the given numbers (the others kept) and returns the four. Raises SlotError for a value out of range."""
    out = read_settings(home)
    keep = owner_set(home)
    for key, value in changes.items():
        if value is None:
            continue
        good = _valid(key, value)
        if good is None:
            if key == "load_line":
                raise SlotError(f"the load line must be a number above 0 and at most {LOAD_MAX:g}")  # stand-in words (picks page)
            low, high = LIMITS[key]
            raise SlotError(f"{key.replace('_', ' ')} must be a whole number from {low} to {high}")  # stand-in words (picks page)
        out[key] = good
        keep.add(key)
    path = settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: out[k] for k in DEFAULTS if k in keep}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    ensure_slot_files(home, out)
    return out


def settings_lines(values: dict) -> list[str]:
    # stand-in words (picks page)
    return [f"Helpers at once: {values['helpers']}",
            f"Helpers that may run a test browser or a server at once: {values['browsers']}",
            f"Full test runs at once: {values['test_runs']}",
            f"Load line: {values['load_line']:g} (the one-minute load average per core; over it this laptop takes nothing new)"]


# ---- the load line ---------------------------------------------------------------------------

def load_per_core() -> float | None:
    """The one-minute load average divided by the number of cores; None when this computer cannot say.
    `RELATE_TEST_LOAD` (tests only) gives a stand-in reading."""
    given = os.environ.get(LOAD_ENV)
    if given is not None:
        try:
            return float(given)
        except ValueError:
            return None
    try:
        one = os.getloadavg()[0]
    except (OSError, AttributeError):
        return None
    cores = os.cpu_count() or 1
    return one / cores


def over_line(home, values: dict | None = None) -> tuple[bool, float | None]:
    """(whether the load is over the laptop's load line, the reading). An unknown reading is never over the line."""
    values = values or read_settings(home)
    reading = load_per_core()
    return (reading is not None and reading > float(values["load_line"])), reading


def over_line_words(reading: float, line: float) -> str:
    # stand-in words (picks page)
    return (f"this laptop's load is {reading:.2f} per core, over its load line of {line:g}, "
            "so it takes no new part until the load comes down")


# ---- the slots -------------------------------------------------------------------------------

def slot_dir(home) -> Path:
    return Path(home) / "overnight" / "slots"


def slot_files(home, kind: str, count: int) -> list[Path]:
    return [slot_dir(home) / f"{kind}-{k}.lock" for k in range(count)]


def ensure_slot_files(home, values: dict | None = None) -> None:
    """Makes the slot files (empty) so a helper, which may not write outside its folder, can open them to lock."""
    values = values or read_settings(home)
    folder = slot_dir(home)
    folder.mkdir(parents=True, exist_ok=True)
    for kind, key in KINDS.items():
        for path in slot_files(home, kind, int(values[key])):
            if not path.exists():
                path.touch()


class Held:
    """A slot that is held: `release` (or the end of a `with`) frees it."""

    def __init__(self, fd: int, kind: str, k: int, waited: bool):
        self.fd, self.kind, self.k, self.waited = fd, kind, k, waited

    def release(self) -> None:
        if self.fd is not None:
            try:
                oscompat.flock(self.fd, oscompat.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()


def _open(path: Path) -> int:
    try:
        return os.open(str(path), os.O_RDONLY)
    except FileNotFoundError:
        raise SlotError(f"the slot file {path} is missing; the runner makes it when it starts") from None  # stand-in words (picks page)


def take(home, kind: str, count: int | None = None, wake: threading.Event | None = None,
         on_wait=None, timeout: float | None = None) -> Held | None:
    """Takes one `kind` slot ("browser" or "test") of the laptop's `count` (the setting when not given). A free slot is taken
    at once; when every slot is taken, `on_wait` is called once and the taker waits with one blocking wait until a slot frees.
    `wake` is the event it waits on: a caller that sets it from elsewhere (the run stopping) ends the wait, and then None is
    returned with no slot held. With `timeout` (seconds) a timer sets the same event, so the wait ends then too."""
    if kind not in KINDS:
        raise SlotError(f"there is no {kind} slot; the slots are {', '.join(KINDS)}")  # stand-in words (picks page)
    count = int(count or read_settings(home)[KINDS[kind]])
    paths = slot_files(home, kind, count)
    fds: list[int] = []
    try:
        for path in paths:
            fds.append(_open(path))
    except SlotError:
        for fd in fds:
            os.close(fd)
        raise
    for k, fd in enumerate(fds):
        try:
            oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
        except BlockingIOError:
            continue
        for other in fds:
            if other != fd:
                os.close(other)
        return Held(fd, kind, k, waited=False)
    if on_wait is not None:
        on_wait()
    won = wake or threading.Event()
    guard = threading.Lock()
    state: dict = {"winner": None, "over": False}

    def wait_for(k: int, fd: int) -> None:  # each thread owns its file: it keeps it when it wins, else frees and closes it
        try:
            oscompat.flock(fd, oscompat.LOCK_EX)
        except OSError:
            os.close(fd)
            return
        with guard:
            if state["winner"] is None and not state["over"]:
                state["winner"] = (k, fd)
                won.set()
                return
        oscompat.flock(fd, oscompat.LOCK_UN)
        os.close(fd)

    for k, fd in enumerate(fds):
        threading.Thread(target=wait_for, args=(k, fd), name=f"slot-{kind}-{k}", daemon=True).start()
    timer = None
    if timeout is not None:
        timer = threading.Timer(max(0.0, float(timeout)), won.set)
        timer.daemon = True
        timer.start()
    won.wait()  # the one blocking wait
    if timer is not None:
        timer.cancel()
    with guard:
        state["over"] = True
        got = state["winner"]
    if got is None:
        return None
    return Held(got[1], kind, got[0], waited=True)


# ---- the slot command, for a helper's step ---------------------------------------------------

def headed_word(argv: list[str]) -> str | None:
    """The word of `argv` that would show a browser window, if any (a first word `open` starts a visible app)."""
    for word in argv:
        low = word.lower()
        if os.path.basename(low) == "open" or low.startswith("open ") or " open " in low or ";open " in low:
            return word
        for bad in HEADED_WORDS:
            if bad in low:
                return word
    return None


def no_window_env(environ: dict) -> dict:
    env = {k: v for k, v in environ.items() if k not in NO_WINDOW_UNSET}
    env.update(NO_WINDOW_SET)
    return env


def run_in_slot(home, kind: str, argv: list[str], out=sys.stderr) -> int:
    """`all-nighter slot KIND -- COMMAND`: waits for a slot, runs the command headless, frees the slot. Returns its exit code."""
    if not argv:
        raise SlotError("give the command after --, for example: slot browser --home HOME -- npx playwright test")  # stand-in words (picks page)
    word = headed_word(argv)
    if word is not None:
        # stand-in words (picks page)
        raise SlotError(f"{word!r} would show a browser window; helpers run browsers headless only, so start it headless")
    values = read_settings(home)
    count = int(values[KINDS[kind]])
    what = "test browser or server" if kind == "browser" else "full test run"

    def said() -> None:
        # stand-in words (picks page)
        print(f"waiting for a {what} slot: this laptop allows {count} at once and all are taken", file=out, flush=True)

    held = take(home, kind, count, on_wait=said)
    with held:
        # the child keeps the slot's lock too, so a slot command killed on its own does not free the slot while its step runs
        proc = subprocess.Popen(argv, env=no_window_env(dict(os.environ)), pass_fds=(held.fd,))

        def forward(signum, frame):  # a stop of the slot command (a tool's time limit) reaches its step
            try:
                proc.send_signal(signum)
            except OSError:
                pass

        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, forward)
        return proc.wait()


def slot_command(home, kind: str) -> str:
    """The words a helper puts before its command to take a `kind` slot."""
    from . import layout
    import shlex
    return f"{shlex.quote(str(layout.SCRIPT))} slot {kind} --home {shlex.quote(str(home))} --"


# ---- clean-up after a crash ------------------------------------------------------------------

def _git(folder, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    from . import safety
    try:
        return subprocess.run(safety.git_args("-C", str(folder), *args), capture_output=True, text=True,
                              env=safety.git_env(), timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "git took too long")


def _merged(project, branch: str, into: list[str]) -> bool:
    tip = _git(project, "rev-parse", "-q", "--verify", f"refs/heads/{branch}^{{commit}}")
    if tip.returncode != 0 or not tip.stdout.strip():
        return False
    for target in into:
        if not target:
            continue
        there = _git(project, "rev-parse", "-q", "--verify", f"refs/heads/{target}^{{commit}}")
        if there.returncode != 0 or not there.stdout.strip():
            continue
        if _git(project, "merge-base", "--is-ancestor", tip.stdout.strip(), there.stdout.strip()).returncode == 0:
            return True
    return False


def _group_names(pgid: int, needles: set[str]) -> bool:
    out = subprocess.run(["ps", "-axww", "-o", "pgid=,stat=,command="], capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0] == str(pgid) and not parts[1].startswith("Z") \
                and any(needle in parts[2] for needle in needles):
            return True
    return False


def _stop_left_group(run_root: Path, data: dict, record: dict) -> tuple[bool, str]:
    """Stops what an earlier helper left in its process group, with the guards of the end of a helper: the leader (when
    alive) is the stamp wrapper, the laptop has not restarted since that run started, and a live process in the group
    names the helper's folder or worktree. Returns (stopped, one line)."""
    from . import power, procs
    pid = record.get("pid")
    n = record.get("n")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or pid == os.getpid() or not procs.any_left(pid):
        return False, ""
    name = f"helper {int(n):02d}" if isinstance(n, int) else "a helper"
    leader = procs.command_of(pid)
    if leader and "gatekeeper.overnight.stamp" not in leader:
        return False, ""   # the id is another program's now
    before, now = data.get("boot_at_start"), power.boot_time()
    if not isinstance(before, (int, float)) or now is None or abs(now - before) > power.BOOT_TOLERANCE:
        # stand-in words (picks page)
        return False, (f"{name} of run {run_root.name} may have left process group {pid} running; the laptop restarted "
                       "since that run (or its boot time is unknown), so it was not stopped")
    needles = set()
    folder = run_root / "helpers" / (f"{int(n):02d}" if isinstance(n, int) else "")
    for path in (folder, Path(record.get("worktree") or "")):
        if str(path) not in ("", "."):
            needles |= {str(path), str(path.resolve())}
    if not _group_names(pid, needles):
        # stand-in words (picks page)
        return False, (f"process group {pid} of {name} of run {run_root.name} is still running, but nothing in it names "
                       "that helper's folder, so it was not stopped")
    for sig, wait in ((signal.SIGTERM, TERM_WAIT), (signal.SIGKILL, KILL_WAIT)):
        try:
            oscompat.kill_group(pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        end = time.monotonic() + wait
        while time.monotonic() < end and procs.any_left(pid):
            time.sleep(0.1)
        if not procs.any_left(pid):
            break
    # stand-in words (picks page)
    return True, f"stopped the processes {name} of run {run_root.name} left running (process group {pid})"


def crashed_runs(home, this_run: Path | None = None) -> list[Path]:
    """The earlier run folders under `home` whose runner began (its process id is saved), is gone and wrote no stop time:
    they crashed or were killed."""
    from . import layout, procs, summary
    out = []
    for root in layout.list_runs(home):
        if this_run is not None and Path(root).resolve() == Path(this_run).resolve():
            continue
        data = layout.read_json(root / "run.json")
        if not isinstance(data, dict) or data.get("stopped_at"):
            continue
        if (root / CLEANED).exists():
            continue   # cleaned up once already: what was left then is listed in that clean-up's own run
        pid = data.get("runner_pid")
        if not isinstance(pid, int) or isinstance(pid, bool) or summary.runner_alive(data) or procs.alive(pid):
            continue   # never started, or its process id still lives (a busy `ps` must never make a live run look dead)
        if _newest_beat_age(root) < QUIET_SECONDS:
            continue   # its heartbeat is recent: it may be alive, so it is left alone
        out.append(root)
    return out


def _newest_beat_age(root: Path) -> float:
    """Seconds since the run's heartbeat file (else its run.json) last changed."""
    for name in ("heartbeat.jsonl", "run.json"):
        try:
            return time.time() - (root / name).stat().st_mtime
        except OSError:
            continue
    return float("inf")


def clean_leftovers(home, project, this_run: Path | None = None) -> dict:
    """After a crash: for each crashed earlier run (`crashed_runs`), stops what its helpers left running and removes each of
    its worktrees that has no uncommitted changes and whose branch is merged (into that run's merged branch or the branch it
    started from; the run's own merged branch only into the branch it started from). Never with --force, never a branch.
    Returns {"stopped": [line], "removed": [path], "listed": [{"path", "why"}], "lines": [line]}."""
    from . import layout
    out: dict = {"stopped": [], "removed": [], "listed": [], "lines": []}
    for root in crashed_runs(home, this_run):
        data = layout.read_json(root / "run.json") or {}
        project_of = data.get("project") or project   # the crashed run's own project
        for record_path in sorted((root / "helpers").glob("*/record.json")):
            record = layout.read_json(record_path)
            if not isinstance(record, dict):
                continue
            stopped, line = _stop_left_group(root, data, record)
            if line:
                (out["stopped"] if stopped else out["lines"]).append(line)
        integration = data.get("integration_branch") or ""
        base = data.get("base_branch") or ""
        try:
            folders = sorted(p for p in (root / "worktrees").iterdir() if p.is_dir())
        except OSError:
            folders = []
        for folder in folders:
            why = _keep_reason(project_of, folder, integration, base)
            if why is None:
                done = _git(project_of, "worktree", "remove", str(folder))
                if done.returncode == 0:
                    out["removed"].append(str(folder))
                    continue
                lines = (done.stderr or done.stdout).strip().splitlines()
                why = "git would not remove it" + (f": {lines[0]}" if lines else "")  # stand-in words (picks page)
            out["listed"].append({"path": str(folder), "why": why})
        try:
            layout.write_json(root / CLEANED, {"at": layout.utc_now(), "by": str(this_run or ""),
                                               "listed": [i for i in out["listed"] if Path(i["path"]).parent.parent == root]})
        except OSError:
            pass
    # stand-in words (picks page)
    out["lines"] = ([*out["stopped"]] + [f"removed the left-over working folder {p}; its branch is kept" for p in out["removed"]]
                    + [f"left the working folder {i['path']} as it is: {i['why']}" for i in out["listed"]] + out["lines"])
    return out


def _keep_reason(project, folder: Path, integration: str, base: str) -> str | None:
    """Why a left-over worktree stays (one plain phrase), or None when it may be removed."""
    head = _git(folder, "symbolic-ref", "--short", "-q", "HEAD")
    branch = head.stdout.strip()
    if head.returncode != 0 or not branch:
        return "it is on no branch"   # stand-in words (picks page)
    status = _git(folder, "status", "--porcelain", "--ignore-submodules=none")
    if status.returncode != 0:
        return "git could not say whether it has changes"   # stand-in words (picks page)
    if status.stdout.strip():
        return "it has uncommitted changes"   # stand-in words (picks page)
    ignored = _git(folder, "status", "--porcelain", "--ignored")
    if ignored.returncode != 0 or any(line.startswith("!!") for line in ignored.stdout.splitlines()):
        return "it has files git ignores, which removing it would delete"   # stand-in words (picks page)
    into = [base] if branch == integration else [integration, base]
    if not _merged(project, branch, into):
        return f"its branch {branch} is not merged"   # stand-in words (picks page)
    return None
