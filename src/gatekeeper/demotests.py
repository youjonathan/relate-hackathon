"""The demo tests (docs/demo-tests.md): a test for each demo step, kept in the team's own project folder and
run by this laptop's runner on this laptop's own checkout; each result is a `TestRun` record OF the step,
written through the gatekeeper by the laptop's helper identity. Only results travel between laptops, never a
test's command.

This module holds the constants, the tests file, running a test, the record shapes and `record_result`; it
imports nothing heavy and never `cli` (a hook run imports `hooks`, which reads `SLIP_LINES` from here). The
command itself is in `demotestscmd`.
"""

import errno
import hashlib
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import oscompat
from .name import PRODUCT_NAME

KIND = "TestRun"
FIELDS = ("at", "result", "commit", "dirty", "seconds", "exit_code", "output")
RESULTS = ("passed", "failed", "timed out")
SWITCH = "demo_tests"
OUTPUT_MAX = 2000          # characters of a test's output kept in its record: the last lines
FOLDER = "demo-tests"      # the folder in the team's project that holds the tests
TESTS_FILE = "tests.toml"  # in FOLDER: each step's command and time limit
ANY_STEP = "*"             # the one table that is no step id: the test of any step with no table of its own

# the slip lines the laptop's helper needs to record a test result
SLIP_LINES = (f"add {KIND} ({', '.join(FIELDS)})", f"link {KIND} OF DemoStep")


DEFAULT_LIMIT = 120        # seconds a test may run when its table gives no `limit`
MAX_LIMIT = 900
MAX_RUN = 2000             # characters of a test's command
BUFFER = 64 * 1024         # bytes of a test's output held while it runs: the last of it
GRACE = 5                  # seconds between the stop signal and the kill
ENV_ALLOWED = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TERM")
# what a test's command also gets on Windows (the shell and the programs it starts fail without these)
WINDOWS_ENV_ALLOWED = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERNAME",
                       "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "PROGRAMFILES",
                       "PROGRAMFILES(X86)", "PROGRAMW6432", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)   # Windows has no SIGKILL; `kill_group` stops the whole job for any signal
SECRET_NAMES = ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH")
SECRET_SHAPES = (re.compile(r"sk-ant-[A-Za-z0-9_-]+"), re.compile(r"gh[pousr]_[A-Za-z0-9]+"),
                 re.compile(r"github_pat_[A-Za-z0-9_]+"), re.compile(r"xox[abprs]-[A-Za-z0-9-]+"),
                 re.compile(r"AKIA[0-9A-Z]{16}"), re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
                 re.compile(r"AIza[0-9A-Za-z_-]{35}"), re.compile(r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9]+"),
                 # a whole private key block; a BEGIN with no END hides to the end of the output
                 re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?"
                            r"(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S),
                 # the tail of a block whose BEGIN was cut off with the start of a full buffer
                 re.compile(r"\A(?:(?!-----BEGIN).)*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----", re.S),
                 re.compile(r"hf_[A-Za-z0-9]{30,}"))
# the password of `scheme://user:password@host`: only the password is hidden
URL_PASSWORD = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/:@]+:)[^\s/]+(@)")
ENV_FILE_MIN = 8           # characters a value in the checkout's own .env files needs to be hidden
ENV_FILE_MAX = 1024 * 1024 # bytes read of one .env file
# one `NAME=value` as dotenv reads it: 'single' (literal), "double" (may hold escapes and real line breaks) or bare
_ENV_ASSIGN = re.compile(r"^[ \t]*(?:export[ \t]+)?[A-Za-z_][A-Za-z0-9_.-]*[ \t]*=[ \t]*"
                         r"(?:'([^']*)'|\"((?:\\.|[^\"\\])*)\"|([^\n]*))", re.M | re.S)
_ENV_ESCAPE = re.compile(r"\\([\"\\n])")
ENV_TEMPLATE_ENDINGS = ("example", "sample", "template", "dist")  # placeholder files: read never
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
    `.git/index.lock`, which the person's own git (or their agent's) may need at that moment."""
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


def test_for(tests: dict[str, Test], step_id: str) -> Test | None:
    """The test of a step: its own table, else the `[steps."*"]` table with the real step id filled in, else None."""
    own = tests.get(step_id)
    if own is not None:
        return own
    any_ = tests.get(ANY_STEP)
    return Test(step_id, any_.run, any_.limit) if any_ is not None else None


def load_tests(checkout) -> dict[str, Test]:
    """The tests file of a checkout, `{step id: Test}`, plus `{"*": Test}` when it has the catch-all table (use
    `test_for` to look a step up); `DemoTestsError` says in one line what is wrong."""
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
        if step_id != ANY_STEP and not _step_id_ok(step_id):
            raise DemoTestsError(f"{shown}: {step_id!r} is not a demo step id (it starts with demostep- ; \"*\" is the table for any other step)")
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


def _env_hidden(text: str) -> set:
    """What to hide of the `NAME=value` lines in the text of one `.env` file: each value as dotenv decodes it
    (`ENV_FILE_MIN` characters or more) and, for a value of several lines, each of its lines of that size."""
    out = set()
    for m in _ENV_ASSIGN.finditer(text):
        single, double, bare = m.groups()
        if single is not None:
            value = single
        elif double is not None:
            value = _ENV_ESCAPE.sub(lambda e: "\n" if e.group(1) == "n" else e.group(1), double)
        else:
            value = re.split(r"\s+#", bare, maxsplit=1)[0].strip()
        value = value.replace("\r\n", "\n")
        if len(value) >= ENV_FILE_MIN:
            out.add(value)
        if "\n" in value:
            out.update(line for line in value.split("\n") if len(line) >= ENV_FILE_MIN)
    return out


def env_file_values(checkout) -> list[str]:
    """The values (`ENV_FILE_MIN` characters or more) of the `NAME=value` lines in the checkout's own `.env` and
    `.env.*` files at its top folder (not the placeholder ones: `.env.example`, `.sample`, `.template`, `.dist`),
    longest first. Read for hiding only: never stored or printed."""
    values = set()
    try:
        names = [p for p in Path(checkout).iterdir() if (p.name == ".env" or p.name.startswith(".env."))
                 and p.name.rsplit(".", 1)[-1] not in ENV_TEMPLATE_ENDINGS]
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
        values |= _env_hidden(text)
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
    text = URL_PASSWORD.sub(r"\1[hidden]\2", text)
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


def _still_max() -> int:   # a step's still is a picture: at most `pins.MAX_PICTURE_BYTES`
    from . import pins
    return pins.MAX_PICTURE_BYTES


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _environment(step_id: str, checkout, still=None) -> dict:
    """What a test's command gets. `still` (a path in the run's own temporary folder) becomes `DEMO_TEST_STILL`: the
    web step template saves a picture of the page there, which becomes the step's picture when the switch `pins` is on."""
    env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}
    if oscompat.IS_WINDOWS:
        env.update({k: os.environ[k] for k in WINDOWS_ENV_ALLOWED if k in os.environ})
    env.update({"CI": "1", "RELATE_NO_BROWSER": "1", "DEMO_TEST_STEP": step_id, "DEMO_TEST_CHECKOUT": str(checkout)})
    if still is not None:
        env["DEMO_TEST_STILL"] = str(still)
    return env


def _read_still(path: Path):
    """The bytes of the still a test left at `path`, or None unless it is a plain PNG file of at most `pins.MAX_PICTURE_BYTES` bytes."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _still_max():
            return None
        with open(path, "rb") as f:
            data = f.read(_still_max() + 1)
    except OSError:
        return None
    return data if len(data) <= _still_max() and data.startswith(PNG_MAGIC) else None


def _stop_group(proc) -> None:
    """SIGTERM to the child's own process group, SIGKILL after `GRACE` seconds if the leader is still there."""
    try:
        oscompat.kill_group(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):  # gone (macOS says Permission denied for a group of zombies)
        pass
    try:
        proc.wait(timeout=GRACE)
    except subprocess.TimeoutExpired:
        pass
    try:
        oscompat.kill_group(proc.pid, KILL)
    except (ProcessLookupError, PermissionError):  # gone (macOS says Permission denied for a group of zombies)
        pass
    proc.wait()


LOCK_DIR_ENV = "RELATE_DEMO_TESTS_DIR"  # only tests set it: the folder of the lock files


def _lock_folder() -> Path:
    """The one folder of the lock files, the same whatever TMPDIR is: under the user's own home (the account's,
    not `$HOME`), in the cache folder of the system."""
    given = os.environ.get(LOCK_DIR_ENV)
    if given:
        return Path(given)
    if oscompat.IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA", "")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / PRODUCT_NAME / "demo-tests"
    import pwd
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / PRODUCT_NAME / "demo-tests"
    xdg = os.environ.get("XDG_CACHE_HOME", "")
    return (Path(xdg) if xdg.startswith("/") else home / ".cache") / PRODUCT_NAME / "demo-tests"


def _lock_path(checkout) -> Path:
    """The lock file of a checkout: outside it, in `_lock_folder`, named by a hash of its real path."""
    digest = hashlib.sha256(str(Path(checkout).resolve()).encode("utf-8")).hexdigest()[:24]
    return _lock_folder() / f"demo-test-{digest}.lock"


def _open_lock_folder(folder: Path) -> int:
    """The lock folder opened (made with mode 0700 when missing); `OSError` when it is a symlink, not a folder,
    not this user's or open to others."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise OSError(e.errno, f"{folder} is a symlink or not a folder") from None
        raise
    st = os.fstat(fd)
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        os.close(fd)
        raise OSError(errno.EPERM, f"{folder} is not this user's own private folder")
    return fd


def _try_lock(path: Path):
    """The open lock file with its exclusive lock taken, or None when another test holds it. The file is opened
    without following a symlink, inside the checked folder."""
    if oscompat.IS_WINDOWS:
        return _try_lock_windows(path)
    dir_fd = _open_lock_folder(path.parent)
    try:
        for attempt in range(20):
            try:
                fd = os.open(path.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dir_fd)
                break
            except FileNotFoundError:  # macOS: two callers creating the same file at once may see this; try again
                if attempt == 19:
                    raise
                time.sleep(0.005)
            except OSError as e:
                if e.errno == errno.ELOOP:
                    raise OSError(e.errno, f"{path} is a symlink") from None
                raise
    finally:
        os.close(dir_fd)
    try:
        oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _try_lock_windows(path: Path):
    """`_try_lock` on Windows: no `dir_fd` or `O_NOFOLLOW` there, so a link (symbolic or junction) is refused
    by `oscompat.refuse_link` before each open. The folder is under the user's own LOCALAPPDATA, which only
    that user (and administrators) can reach, so there is no owner check."""
    folder = path.parent
    folder.parent.mkdir(parents=True, exist_ok=True)
    oscompat.refuse_link(folder)
    folder.mkdir(exist_ok=True)
    oscompat.refuse_link(folder)
    if not folder.is_dir():
        raise OSError(errno.ENOTDIR, f"{folder} is not a folder")
    oscompat.refuse_link(path)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0), 0o600)
    try:
        oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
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
        oscompat.kill_group(proc.pid, KILL)
    except (ProcessLookupError, PermissionError):  # gone (macOS says Permission denied for a group of zombies)
        pass


NO_SH = "A demo test's run line needs the sh that comes with Git for Windows, and it is not on the PATH. Install Git for Windows, then run the test again."


def _shell_argv(run: str) -> list[str]:
    """The command that runs a test's `run` line: `/bin/sh -c`. On Windows the line is still a one-line `sh`
    command (docs/demo-tests.md), run by the `sh` of Git for Windows: the first `sh` on the PATH, else the
    one in Git's own folder; `DemoTestsError` when there is none."""
    if not oscompat.IS_WINDOWS:
        return ["/bin/sh", "-c", run]
    found = shutil.which("sh")
    if not found:
        for var in ("PROGRAMFILES", "PROGRAMW6432", "LOCALAPPDATA"):
            base = os.environ.get(var)
            for rel in (("Git", "bin", "sh.exe"), ("Programs", "Git", "bin", "sh.exe")):
                if base and Path(base, *rel).is_file():
                    found = str(Path(base, *rel))
                    break
            if found:
                break
    if not found:
        raise DemoTestsError(NO_SH)
    return [found, "-c", run]


def run_test(test: Test, checkout, stop=None) -> dict:
    """Run one test in the checkout, to its limit. Returns `result`, `exit_code`, `seconds`, `output`, `commit`
    and `dirty` (all text). The command and the environment are never part of the answer. One test at a time per
    checkout: it first waits for an exclusive lock on a file outside the checkout (`_lock_path`, in one folder of the user's own), let go when the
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
    still_dir = tempfile.mkdtemp(prefix="demo-test-still-")   # mode 0700; gone when the run is over, whatever happens
    try:
        result = _run_in(test, checkout, stop, Path(still_dir) / "still.png")
        data = _read_still(Path(still_dir) / "still.png")
    finally:
        shutil.rmtree(still_dir, ignore_errors=True)
    if data is not None:
        result["still"] = data   # bytes: `record_still` stores them when the switch `pins` is on; never part of a record
    return result


def _run_in(test: Test, checkout, stop, still: Path) -> dict:
    commit, dirty = commit_of(checkout)
    hide = env_file_values(checkout)
    buf = bytearray()
    started = time.monotonic()
    proc = oscompat.popen_group(_shell_argv(test.run), cwd=str(checkout), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env=_environment(test.step, checkout, still))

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
            raise DemoTestsError("All-Nighter stopped before the result was recorded") from None
        except client.NoAnswer as e:
            raise DemoTestsError(f"All-Nighter gave no answer, so the result may or may not be recorded ({e})") from None
        outcome = answer.get("outcome") if isinstance(answer, dict) else None
        if not (isinstance(answer, dict) and answer.get("ok") is True and isinstance(outcome, dict)
                and outcome.get("outcome") == "accepted"):
            why = (outcome or {}).get("reason") if isinstance(outcome, dict) else None
            raise DemoTestsError(f"All-Nighter did not take the result: {why or answer.get('error') or answer}")
    record_still(copy_dir, step_id, result)
    return actions_[0]["item_id"]


_STEP_PICTURE = "MATCH (p:Picture {hash: $hash})-[:OF]->(s:DemoStep {id: $step}) RETURN p.id AS id LIMIT 1"


def _step_has_picture(copy_dir, step_id: str, digest: str) -> bool:
    """True when the step already has a Picture with these bytes' hash. Any trouble reading answers False (the still is
    then recorded as before)."""
    try:
        from pathlib import Path
        from . import sorting
        from .pagedata import ReadOnlyConnection
        conn = ReadOnlyConnection(Path(copy_dir) / "graph")
        try:
            return bool(sorting.run(conn, _STEP_PICTURE, {"hash": digest, "step": step_id}))
        finally:
            conn.close()
    except Exception:
        return False


def record_still(copy_dir, step_id: str, result: dict, by: str = "demo test") -> str | None:
    """With the switch `pins` on for the copy, store the still a test left (`result["still"]`, PNG bytes) and record it
    as a Picture of the step (source `demo-step`); returns the Picture's id, or None when the step already has a Picture
    with the same hash (nothing new is recorded, so its pins stay on the newest picture). Never raises and never changes the test's
    result: with the switch off, no still, or any trouble, it does nothing and answers None."""
    data = result.get("still") if isinstance(result, dict) else None
    if not isinstance(data, bytes):
        return None
    try:
        from . import pictures, pins, switches
        if not switches.is_on("pins", copy_dir):
            return None
        stored = pictures.store_bytes(copy_dir, data)
        if _step_has_picture(copy_dir, step_id, stored["hash"]):
            return None   # the same picture again: the pins on the step's picture stay on the newest one
        return pins.record_picture(copy_dir, hash=stored["hash"], ext=stored["ext"], width=stored["width"],
                                   height=stored["height"], source="demo-step", by=by, step=step_id)
    except Exception:
        return None
