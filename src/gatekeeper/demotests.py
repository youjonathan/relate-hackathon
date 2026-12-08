"""The demo tests (docs/demo-tests.md): a test for each demo step, kept in the team's own project folder and
run by this laptop's runner on this laptop's own checkout; each result is a `TestRun` record OF the step,
written through the gatekeeper by the laptop's helper identity. Only results travel between laptops, never a
test's command.

This module holds the constants, the tests file, running a test, the record shapes and `record_result`; it
imports nothing heavy and never `cli` (a hook run imports `hooks`, which reads `SLIP_LINES` from here). The
command itself is in `demotestscmd`.
"""

import fcntl
import hashlib
import os
import re
import secrets
import signal
import subprocess
import threading
import tempfile
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

KIND = "TestRun"
FIELDS = ("at", "result", "commit", "dirty", "seconds", "exit_code", "output")
RESULTS = ("passed", "failed", "timed out")
SWITCH = "demo_tests"
OUTPUT_MAX = 2000          # characters of a test's output kept in its record: the last lines
FOLDER = "demo-tests"      # the folder in the team's project that holds the tests
TESTS_FILE = "tests.toml"  # in FOLDER: each step's command and time limit

# the slip lines the laptop's helper needs to record a test result
SLIP_LINES = (f"add {KIND} ({', '.join(FIELDS)})", f"link {KIND} OF DemoStep")


DEFAULT_LIMIT = 120        # seconds a test may run when its table gives no `limit`
MAX_LIMIT = 900
MAX_RUN = 2000             # characters of a test's command
BUFFER = 64 * 1024         # bytes of a test's output held while it runs: the last of it
GRACE = 5                  # seconds between the stop signal and the kill
ENV_ALLOWED = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TERM")
SECRET_NAMES = ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH")
SECRET_SHAPES = (re.compile(r"sk-ant-[A-Za-z0-9_-]+"), re.compile(r"gh[pousr]_[A-Za-z0-9]+"),
                 re.compile(r"github_pat_[A-Za-z0-9_]+"), re.compile(r"xox[abprs]-[A-Za-z0-9-]+"),
                 re.compile(r"AKIA[0-9A-Z]{16}"), re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
                 re.compile(r"AIza[0-9A-Za-z_-]{35}"), re.compile(r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9]+"),
                 # a whole private key block; a BEGIN with no END hides to the end of the output
                 re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S),
                 # the tail of a block whose BEGIN was cut off with the start of a full buffer
                 re.compile(r"\A(?:(?!-----BEGIN).)*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S))
ENV_FILE_MIN = 8           # characters a value in the checkout's own .env files needs to be hidden
ENV_FILE_MAX = 1024 * 1024 # bytes read of one .env file
_ENV_LINE = re.compile(r"\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_.-]*\s*=\s*(.*?)\s*$")
TEMPLATE = Path(__file__).resolve().parent / "demotests_templates" / "web_step.py"
TEMPLATE_NAME = "web_step.py"
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class DemoTestsError(Exception):
    """One plain reason a test cannot be loaded, run or recorded."""


class TestStopped(DemoTestsError):
    """The stop signal given to `run_test` came while the test ran: its process group was stopped and no result
    exists."""
    __test__ = False  # not a pytest test class, whatever imports it


@dataclass(frozen=True)
class Test:
    __test__ = False  # not a pytest test class, whatever imports it
    step: str
    run: str
    limit: int


def _git(folder, *args, timeout=30):
    """One git command in a folder, or None when it cannot run. `GIT_OPTIONAL_LOCKS=0`: it never takes
    `.git/index.lock`, which the person's own git (or their AI helper's) may need at that moment."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    try:
        return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


def checkout_of(project) -> Path:
    """The checkout's top folder: git's, else the folder itself."""
    project = Path(project).resolve()
    out = _git(project, "rev-parse", "--show-toplevel", timeout=20)
    if out is None:
        return project
    top = out.stdout.strip()
    return Path(top).resolve() if out.returncode == 0 and top else project


def tests_path(checkout) -> Path:
    return Path(checkout) / FOLDER / TESTS_FILE


def _step_id_ok(step_id) -> bool:
    from .schema import ITEM_ID
    return (isinstance(step_id, str) and step_id.startswith("demostep-") and len(step_id) > len("demostep-")
            and ITEM_ID.fullmatch(step_id) is not None)


def load_tests(checkout) -> dict[str, Test]:
    """The tests file of a checkout, `{step id: Test}`; `DemoTestsError` says in one line what is wrong."""
    path = tests_path(checkout)
    shown = f"{FOLDER}/{TESTS_FILE}"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise DemoTestsError(f"no demo tests in this checkout: {shown} is missing") from None
    except (OSError, UnicodeDecodeError) as e:
        raise DemoTestsError(f"{shown} cannot be read: {getattr(e, 'strerror', None) or e}") from None
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise DemoTestsError(f"{shown} is not valid TOML: {e}") from None
    for key in data:
        if key != "steps":
            raise DemoTestsError(f"{shown} has a top-level key {key!r}: only [steps.\"<step id>\"] tables are allowed")
    steps = data.get("steps", {})
    if not isinstance(steps, dict):
        raise DemoTestsError(f"{shown}: steps must be a table of tables, one per step id")
    out = {}
    for step_id, table in steps.items():
        if not _step_id_ok(step_id):
            raise DemoTestsError(f"{shown}: {step_id!r} is not a demo step id (it starts with demostep-)")
        if not isinstance(table, dict):
            raise DemoTestsError(f"{shown}: step {step_id} must be a table with run and limit")
        for key in table:
            if key not in ("run", "limit"):
                raise DemoTestsError(f"{shown}: step {step_id} has the key {key!r}: only run and limit are allowed")
        run = table.get("run")
        if not isinstance(run, str):
            raise DemoTestsError(f"{shown}: step {step_id} needs run, the command as one line of text")
        if not run.strip():
            raise DemoTestsError(f"{shown}: step {step_id} has an empty run")
        if "\n" in run or "\r" in run:
            raise DemoTestsError(f"{shown}: step {step_id}: run must be one line")
        if len(run) > MAX_RUN:
            raise DemoTestsError(f"{shown}: step {step_id}: run is over {MAX_RUN} characters")
        limit = table.get("limit", DEFAULT_LIMIT)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise DemoTestsError(f"{shown}: step {step_id}: limit must be a whole number of seconds, 1 to {MAX_LIMIT}")
        out[step_id] = Test(step_id, run, limit)
    return out


def commit_of(checkout) -> tuple[str, str]:
    """`(commit, dirty)` of a checkout: HEAD (empty outside git or with no commit) and "yes" when a tracked file
    differs from it, else "no"."""
    def git(*args):
        return _git(checkout, *args)
    head = git("rev-parse", "HEAD")
    commit = head.stdout.strip() if head is not None and head.returncode == 0 else ""
    st = git("status", "--porcelain", "--untracked-files=no")
    dirty = "yes" if st is not None and st.returncode == 0 and st.stdout.strip() else "no"
    return commit, dirty


def _secret_values() -> list[str]:
    return sorted({v for k, v in os.environ.items()
                   if any(n in k.upper() for n in SECRET_NAMES) and len(v) >= 8}, key=len, reverse=True)


def env_file_values(checkout) -> list[str]:
    """The values (`ENV_FILE_MIN` characters or more) of the `NAME=value` lines in the checkout's own `.env` and
    `.env.*` files at its top folder, longest first. Read for hiding only: never stored or printed."""
    values = set()
    try:
        names = [p for p in Path(checkout).iterdir() if p.name == ".env" or p.name.startswith(".env.")]
    except OSError:
        return []
    for path in names:
        try:
            if not path.is_file():
                continue
            with open(path, "rb") as f:
                text = f.read(ENV_FILE_MAX).decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            m = _ENV_LINE.fullmatch(line)
            if not m:
                continue
            value = m.group(1)
            if value and value[0] in "\"'" and value.count(value[0]) >= 2:
                value = value[1:value.index(value[0], 1)]
            else:
                value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
            if len(value) >= ENV_FILE_MIN:
                values.add(value)
    return sorted(values, key=len, reverse=True)


def clean_output(raw: bytes, hide=()) -> str:
    """A test's output as kept: decoded, free of control characters, of anything shaped like a secret and of the
    values in `hide`, cut to the last whole lines that fit `OUTPUT_MAX` characters."""
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    text = _CONTROL.sub("", _ANSI.sub("", text))
    for value in [*_secret_values(), *hide]:
        text = text.replace(value, "[hidden]")
    for shape in SECRET_SHAPES:
        text = shape.sub("[hidden]", text)
    lines = text.rstrip("\n").split("\n") if text.strip() else []
    if len(raw) >= BUFFER and lines:
        lines = lines[1:] or lines  # the first line of a full buffer may be cut in the middle
    kept, size = [], 0
    for line in reversed(lines):
        add = len(line) + (1 if kept else 0)
        if size + add > OUTPUT_MAX:
            break
        kept.append(line)
        size += add
    if not kept and lines:
        kept = [lines[-1][-OUTPUT_MAX:]]
    return "\n".join(reversed(kept))


def _environment(step_id: str, checkout) -> dict:
    env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}
    env.update({"CI": "1", "RELATE_NO_BROWSER": "1", "DEMO_TEST_STEP": step_id, "DEMO_TEST_CHECKOUT": str(checkout)})
    return env


def _stop_group(proc) -> None:
    """SIGTERM to the child's own process group, SIGKILL after `GRACE` seconds if the leader is still there."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):  # gone (macOS says Permission denied for a group of zombies)
        pass
    try:
        proc.wait(timeout=GRACE)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):  # gone (macOS says Permission denied for a group of zombies)
        pass
    proc.wait()


def _lock_path(checkout) -> Path:
    """The lock file of a checkout: outside it, named by a hash of its real path."""
    digest = hashlib.sha256(str(Path(checkout).resolve()).encode("utf-8")).hexdigest()[:24]
    return Path(tempfile.gettempdir()) / f"relate-demo-tests-{digest}.lock"


def _try_lock(path: Path):
    """The open lock file with its exclusive lock taken, or None when another test holds it."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def checkout_busy(checkout) -> bool:
    """True when a test is running on this checkout (on this laptop) right now."""
    try:
        fd = _try_lock(_lock_path(checkout))
    except OSError:
        return False
    if fd is None:
        return True
    os.close(fd)  # closing lets the lock go
    return False


def _take_lock(checkout, stop):
    """Wait for this checkout's lock: one test at a time per checkout. While waiting, `stop` (and Ctrl-C) are
    honoured: `TestStopped` is raised when `stop` is set. Returns the open file; closing it lets the lock go."""
    path = _lock_path(checkout)
    while True:
        try:
            fd = _try_lock(path)
        except OSError as e:
            raise DemoTestsError(f"cannot take the lock for this checkout ({getattr(e, 'strerror', None) or e})") from None
        if fd is not None:
            return fd
        if stop is not None and stop.is_set():
            raise TestStopped("the test was stopped before it started")
        time.sleep(0.1)


def _kill_group(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):  # gone (macOS says Permission denied for a group of zombies)
        pass


def run_test(test: Test, checkout, stop=None) -> dict:
    """Run one test in the checkout, to its limit. Returns `result`, `exit_code`, `seconds`, `output`, `commit`
    and `dirty` (all text). The command and the environment are never part of the answer. One test at a time per
    checkout: it first waits for an exclusive lock on a file outside the checkout (`_lock_path`), let go when the
    test's process group is gone; while it waits, `stop` is honoured. `stop` (a `threading.Event`): when it is set
    while the test runs, the test's process group gets the stop signal and the kill as at the time limit, and
    `TestStopped` is raised: a stopped test has no result. Any other exception or interrupt (Ctrl-C) while the
    test runs stops its group the same way and is raised again."""
    lock = _take_lock(checkout, stop)
    try:
        return _run_locked(test, checkout, stop)
    finally:
        os.close(lock)


def _run_locked(test: Test, checkout, stop) -> dict:
    commit, dirty = commit_of(checkout)
    hide = env_file_values(checkout)
    buf = bytearray()
    started = time.monotonic()
    proc = subprocess.Popen(["/bin/sh", "-c", test.run], cwd=str(checkout), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                            env=_environment(test.step, checkout))

    def drain():
        fd = proc.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                return
            if not chunk:
                return
            buf.extend(chunk)
            if len(buf) > BUFFER:
                del buf[:-BUFFER]

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    timed_out = stopped = False
    try:
        try:
            if stop is None:
                proc.wait(timeout=test.limit)
            else:
                while True:
                    left = test.limit - (time.monotonic() - started)
                    if left <= 0:
                        raise subprocess.TimeoutExpired(test.run, test.limit)
                    try:
                        proc.wait(timeout=min(0.1, left))
                        break
                    except subprocess.TimeoutExpired:
                        if stop.is_set():
                            stopped = True
                            _stop_group(proc)
                            break
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop_group(proc)
        seconds = time.monotonic() - started
        reader.join(GRACE if timed_out else 2)
        if reader.is_alive():  # something left in the group still holds the pipe: it is ours, so stop it
            _stop_group(proc)
            reader.join(GRACE)
    except BaseException:  # an interrupt (Ctrl-C) or any error: the test must not outlive this call
        try:
            _stop_group(proc)
        finally:
            _kill_group(proc)
            proc.stdout.close()
        raise
    _kill_group(proc)  # whatever the test left behind in its group goes too, so the next test starts clean
    proc.stdout.close()
    if stopped:
        raise TestStopped("the test was stopped before it finished")
    code = proc.returncode
    result = "timed out" if timed_out else "passed" if code == 0 else "failed"
    return {"result": result, "exit_code": "" if timed_out else str(code), "seconds": f"{seconds:.1f}",
            "output": clean_output(bytes(buf), hide), "commit": commit, "dirty": dirty}


def testrun_actions(copy_name: str, step_id: str, result: dict) -> list[dict]:
    """The two requests that record a result: a TestRun and its link OF the step. `at` is the gatekeeper's to
    set. The test's command, limit and environment are never in them."""
    from . import actions
    item_id = actions.id_prefix(KIND, copy_name) + secrets.token_hex(4)
    fields = {k: result[k] for k in ("result", "commit", "dirty", "seconds", "exit_code", "output")}
    return [{"action": "add_item", "kind": KIND, "item_id": item_id, "fields": fields},
            {"action": "add_link", "link": "OF", "from_id": item_id, "to_id": step_id}]


def record_result(copy_dir, step_id: str, result: dict) -> str:
    """Send a result to the running gatekeeper (its socket); returns the TestRun's id. `DemoTestsError` says why
    it was not taken. Never written down for later: a note would carry the time it was taken in, not the time
    the test ran."""
    from . import client
    name = client.copy_name(copy_dir)
    if name is None:
        raise DemoTestsError(f"{copy_dir} has no readable copy.toml")
    actions_ = testrun_actions(name, step_id, result)
    for action in actions_:
        try:
            answer = client.call(copy_dir, {"op": "submit", "request": action}, timeout=15)
        except client.GatekeeperDown:
            raise DemoTestsError("the gatekeeper stopped before the result was recorded") from None
        except client.NoAnswer as e:
            raise DemoTestsError(f"the gatekeeper gave no answer, so the result may or may not be recorded ({e})") from None
        outcome = answer.get("outcome") if isinstance(answer, dict) else None
        if not (isinstance(answer, dict) and answer.get("ok") is True and isinstance(outcome, dict)
                and outcome.get("outcome") == "accepted"):
            why = (outcome or {}).get("reason") if isinstance(outcome, dict) else None
            raise DemoTestsError(f"the gatekeeper did not take the result: {why or answer.get('error') or answer}")
    return actions_[0]["item_id"]
