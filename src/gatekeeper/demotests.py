"""The demo tests (docs/demo-tests.md): a test for each demo step, kept in the team's own project folder and
run by this laptop's runner on this laptop's own checkout; each result is a `TestRun` record OF the step,
written through the gatekeeper by the laptop's helper identity. Only results travel between laptops, never a
test's command.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here.
"""

import argparse
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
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
                 re.compile(r"AKIA[0-9A-Z]{16}"))
TEMPLATE = Path(__file__).resolve().parent / "demotests_templates" / "web_step.py"
TEMPLATE_NAME = "web_step.py"
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class DemoTestsError(Exception):
    """One plain reason a test cannot be loaded, run or recorded."""


@dataclass(frozen=True)
class Test:
    __test__ = False  # not a pytest test class, whatever imports it
    step: str
    run: str
    limit: int


def checkout_of(project) -> Path:
    """The checkout's top folder: git's, else the folder itself."""
    project = Path(project).resolve()
    try:
        out = subprocess.run(["git", "-C", str(project), "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, stdin=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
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
        try:
            return subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
    head = git("rev-parse", "HEAD")
    commit = head.stdout.strip() if head is not None and head.returncode == 0 else ""
    st = git("status", "--porcelain", "--untracked-files=no")
    dirty = "yes" if st is not None and st.returncode == 0 and st.stdout.strip() else "no"
    return commit, dirty


def _secret_values() -> list[str]:
    return sorted({v for k, v in os.environ.items()
                   if any(n in k.upper() for n in SECRET_NAMES) and len(v) >= 8}, key=len, reverse=True)


def clean_output(raw: bytes) -> str:
    """A test's output as kept: decoded, free of control characters and of anything shaped like a secret, cut to
    the last whole lines that fit `OUTPUT_MAX` characters."""
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    text = _CONTROL.sub("", _ANSI.sub("", text))
    for value in _secret_values():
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
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=GRACE)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


def run_test(test: Test, checkout) -> dict:
    """Run one test in the checkout, to its limit. Returns `result`, `exit_code`, `seconds`, `output`, `commit`
    and `dirty` (all text). The command and the environment are never part of the answer."""
    commit, dirty = commit_of(checkout)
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
    timed_out = False
    try:
        proc.wait(timeout=test.limit)
    except subprocess.TimeoutExpired:
        timed_out = True
        _stop_group(proc)
    seconds = time.monotonic() - started
    reader.join(GRACE if timed_out else 2)
    if reader.is_alive():  # something left in the group still holds the pipe: it is ours, so stop it
        _stop_group(proc)
        reader.join(GRACE)
    proc.stdout.close()
    code = proc.returncode
    result = "timed out" if timed_out else "passed" if code == 0 else "failed"
    return {"result": result, "exit_code": "" if timed_out else str(code), "seconds": f"{seconds:.1f}",
            "output": clean_output(bytes(buf)), "commit": commit, "dirty": dirty}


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


# ---- the command ---------------------------------------------------------------------------

def _current_steps(copy_dir, idea) -> list[dict]:
    """The steps of the copy's current demo, in the demo's order, read as `demo` reads them."""
    from . import cli, demostate
    from .copy import Copy
    import relate
    copy = Copy.open(copy_dir)
    if not all(k in copy.kinds.fields for k in ("Demo", "DemoStep", "Run")):
        raise DemoTestsError(f"{copy.name} is not a team copy: its kinds have no Demo, so it has no demo steps")
    try:
        conn = cli._open_read_only(copy)
    except cli.CliError as e:
        raise DemoTestsError(str(e)) from None
    try:
        try:
            return demostate._Graph(demostate.Reader(conn), idea).steps
        except demostate.DemoStateError as e:
            raise DemoTestsError(str(e)) from None
        except relate.Error as e:
            raise DemoTestsError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                                 "is something else using it?") from None
    finally:
        conn.close()


def _one_line(text) -> str:
    return " ".join(str(text).split())


def _init(checkout: Path, steps: list[dict]) -> None:
    folder = checkout / FOLDER
    target = folder / TESTS_FILE
    if target.exists():
        raise DemoTestsError(f"{FOLDER}/{TESTS_FILE} already exists in {checkout}: not overwritten")
    lines = ["# The demo tests: one test for each step of the team's demo, run by `python -m gatekeeper demo test`",
             "# on this laptop, in this checkout. Take the comment marks off a table and fill in its command.",
             "# run: a one-line command, run by /bin/sh from the top folder of the checkout; it passes when it exits 0.",
             f"# limit: seconds it may run (default {DEFAULT_LIMIT}, at most {MAX_LIMIT}).",
             "# Only the results are shared with the team, never the commands.", ""]
    for s in steps:
        lines += [f"# step {s['number']}: {_one_line(s['text'])}", f'# [steps."{s["id"]}"]', '# run = "..."',
                  f"# limit = {DEFAULT_LIMIT}", ""]
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {target} with {len(steps)} steps, each commented out")
    template = folder / TEMPLATE_NAME
    if template.exists():
        print(f"kept {template}: it was already there")
    else:
        shutil.copyfile(TEMPLATE, template)
        print(f"wrote {template}: a starting point for a web step")


def _list(steps: list[dict], tests: dict[str, Test] | None) -> None:
    for s in steps:
        t = (tests or {}).get(s["id"])
        print(f"step {s['number']}: {s['text']}")
        print(f"   run: {t.run} (limit {t.limit} s)" if t else "   no test")


def _verdict(n: int, r: dict) -> str:
    where = (f"on commit {r['commit'][:7]}" + (" with uncommitted changes" if r["dirty"] == "yes" else "")
             if r["commit"] else "outside git")
    if r["result"] == "passed":
        return f"step {n}: passed in {r['seconds']} s {where}"
    if r["result"] == "timed out":
        return f"step {n}: timed out after {r['limit']} s {where}"
    lines = [x for x in r["output"].split("\n") if x.strip()]
    last = f"; last line: {lines[-1][:200]}" if lines else ""
    return f"step {n}: failed (exit {r['exit_code']}) in {r['seconds']} s {where}{last}"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gatekeeper demo test",
                                description="run the demo tests of this checkout and record each result")
    p.add_argument("dir", metavar="DIR", help="the copy folder")
    p.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    p.add_argument("--idea", metavar="ID", help="the idea, when the copy has more than one")
    p.add_argument("--step", metavar="ID", action="append", help="run only this step (repeat for more)")
    p.add_argument("--list", action="store_true", help="show each step and its test; run nothing")
    p.add_argument("--init", action="store_true", help="write a tests file with every step commented out; run nothing")
    return p


def main(argv=None) -> int:
    """`python -m gatekeeper demo test ...` (docs/demo-tests.md). 0 when at least one test ran and all passed (or
    `--list` and `--init` worked); 1 with one `error:` line otherwise."""
    args = _parser().parse_args(argv)
    try:
        return _main(args)
    except DemoTestsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename else ""), file=sys.stderr)
        return 1
    except Exception as e:
        from .copy import CopyError
        if isinstance(e, CopyError):
            print(f"error: {e}", file=sys.stderr)
            return 1
        raise


def _main(args) -> int:
    from . import client, switches
    copy_dir = Path(args.dir)
    if not switches.is_on(SWITCH, copy_dir):
        raise DemoTestsError(f"the demo tests are switched off here (the switch {SWITCH} in src/gatekeeper/app/switches.json)")
    project = Path(args.project) if args.project else Path.cwd()
    if not project.is_dir():
        raise DemoTestsError(f"the project folder {project} is not a folder")
    checkout = checkout_of(project)
    running = not (args.list or args.init)
    if running:
        try:
            client.call(copy_dir, {"op": "ping"}, timeout=5)
        except client.GatekeeperDown:
            raise DemoTestsError("the gatekeeper is not running, so no test was run (start it with ./start)") from None
        except client.NoAnswer:
            raise DemoTestsError("the gatekeeper did not answer, so no test was run") from None
    steps = _current_steps(copy_dir, args.idea)
    if args.init:
        _init(checkout, steps)
        return 0
    if args.list:
        try:
            tests = load_tests(checkout)
        except DemoTestsError as e:
            print(f"note: {e}", file=sys.stderr)
            tests = {}
        _list(steps, tests)
        return 0
    tests = load_tests(checkout)
    wanted = args.step or []
    known = {s["id"] for s in steps}
    unknown = [w for w in wanted if w not in known]
    if unknown:
        raise DemoTestsError(f"no such step in the current demo: {', '.join(unknown)}; nothing was run")
    passed = failed = timed = missing = 0
    for s in steps:
        if wanted and s["id"] not in wanted:
            continue
        test = tests.get(s["id"])
        if test is None:
            print(f"step {s['number']}: no test")
            missing += 1
            continue
        r = run_test(test, checkout)
        print(_verdict(s["number"], {**r, "limit": test.limit}), flush=True)
        record_result(copy_dir, s["id"], r)
        if r["result"] == "passed":
            passed += 1
        elif r["result"] == "failed":
            failed += 1
        else:
            timed += 1
    ran = passed + failed + timed
    print(f"{ran} tests: {passed} passed, {failed} failed, {timed} timed out; {missing} steps have no test.")
    return 0 if ran and passed == ran else 1
