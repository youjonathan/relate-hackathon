"""The run's own check of a part before it counts as done, behind the switch `done_checks` (`docs/overnight.md`).

Today a helper's `DONE-WHEN <k>: PASS - <proof>` lines are its own words. With the switch on the runner also
checks: the run's own test command (the one the merge runs, never a second time), the test of each demo step
that shows the part, and the files the helper's last message names (`CHANGED: <path>` lines) against what its
branch changed. Each check makes a result (the shapes are in the build's `common.md`; they are saved in the
helper's `record.json` as `checks`). The first half holds the switch, the readers of the report and the results the
merge's own run and the file comparison make; the second half finds the demo steps that show a part and runs
their tests inside the pending merge (`StepPlan`); `passed`, `failing_lines` and `count_passed` read a list of
them."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from gatekeeper import demotests, switches

from . import merge, safety

SWITCH = "done_checks"
PATHS_MAX = 200
PATH_MAX = 300
LINE_MAX = 200
NAMES_SHOWN = 5
TITLE_MAX = 60

_LEAD = " \t-*>`#"
_NUMBER = re.compile(r"^\d+\s*[.)]\s*")
_CHANGED = re.compile(r"^CHANGED\s*:\s*(.*)$", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def on(copy_dir=None) -> bool:
    """Whether the switch `done_checks` is on (`switches.is_on`)."""
    return switches.is_on(SWITCH, copy_dir)


# ---- the files the report names ------------------------------------------------------------

def _clean_path(text: str) -> str | None:
    path = text.strip().strip("`'\"*").strip()
    while path.startswith("./"):
        path = path[2:]
    path = path.rstrip(".,;:").strip().strip("`'\"").strip()
    if not path or path.startswith("/") or ".." in path.split("/"):
        return None
    return path[:PATH_MAX]


def changed_lines(text: str) -> list[str]:
    """The paths a helper's last message names in lines of the form `CHANGED: <path>` (one path, or several
    separated by commas), in order, without repeats. The same decorations as the `DONE-WHEN` lines are accepted
    (a leading `-`, `*`, number, `**bold**`, backticks). Absolute paths and paths with a `..` part are left out;
    at most 200 paths, each cut to 300 characters."""
    out: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.lstrip(_LEAD)
        line = _NUMBER.sub("", line, count=1).lstrip(_LEAD)
        found = _CHANGED.match(line)
        if not found:
            continue
        rest = found.group(1).lstrip("*` \t").rstrip()
        for piece in rest.split(","):
            path = _clean_path(piece)
            if path and path not in out:
                out.append(path)
    return out[:PATHS_MAX]


def _touched(path: str, diff: list[str]) -> bool:
    if path in diff:
        return True
    folder = path.rstrip("/") + "/"
    return any(d.startswith(folder) for d in diff)


def files_check(project: Path, start: str, tip: str, named: list[str]) -> dict:
    """The `files` result: whether each path the report names is in what the branch changed between `start` and
    `tip` (`git diff --name-only --no-renames`, read in the project's own folder with the run's safe git
    settings). A named folder counts when a changed file is under it. No names: nothing is compared
    (`passed` None). A diff that cannot be read gives a `note` result, never a fail."""
    named = list(named or [])
    if not named:
        return {"kind": "files", "passed": None, "named": [], "not_touched": [],
                "line": "its report named no files, so none were compared"}  # stand-in words (picks page)
    done = merge._git(Path(project), "diff", "--name-only", "--no-renames", start, tip, read=True,
                      timeout=merge.GIT_TIMEOUT)
    if done.returncode != 0:
        if getattr(done, "timed_out", False):
            why = "timed out"
        else:
            lines = [x for x in (done.stderr or done.stdout).strip().splitlines() if x.strip()]
            why = lines[-1].strip()[:LINE_MAX] if lines else "timed out"
        return {"kind": "note", "passed": None,
                "line": f"its changes could not be read, so the files its report names were not compared ({why})"}  # stand-in words (picks page)
    diff = [x for x in done.stdout.splitlines() if x]
    missing = [p for p in named if not _touched(p, diff)]
    if not missing:
        n = len(named)
        line = (f"the {n} file its report names is in its branch's changes" if n == 1  # stand-in words (picks page)
                else f"the {n} files its report names are all in its branch's changes")  # stand-in words (picks page)
        return {"kind": "files", "passed": True, "named": named, "not_touched": [], "line": line}
    shown = ", ".join(missing[:NAMES_SHOWN])
    if len(missing) > NAMES_SHOWN:
        shown += f" and {len(missing) - NAMES_SHOWN} more"
    return {"kind": "files", "passed": False, "named": named, "not_touched": missing,
            "line": f"your report names {shown}, which your branch does not change"}  # stand-in words (picks page)


# ---- the run's own test command ------------------------------------------------------------

def last_line(log_path: Path, start: int = 0) -> str:
    """The last non-empty line written to the file from byte `start` on, leaving out the `$ ` header lines and
    the `[stopped: ...]` lines; UTF-8 with replacement, control characters dropped, at most 200 characters;
    "" when there is none. The stored token and the kit's keys are hidden in it as the run hides them in its logs."""
    try:
        with open(log_path, "rb") as log:
            log.seek(max(0, int(start)))
            text = log.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    token = safety.stored_token()
    pairs = [(t, "[key]") for t in safety.key_texts(None)] + ([(token, "[token]")] if token else [])
    for secret, marker in sorted(pairs, key=lambda p: -len(p[0])):
        text = text.replace(secret, marker)
    for line in reversed(text.splitlines()):
        line = _CONTROL.sub("", line).strip()
        if line and not line.startswith(("$ ", "[stopped:")):
            return line[:LINE_MAX]
    return ""


def tests_result(merge_result: dict, log_path: Path, timeout_min, log_start: int = 0) -> dict | None:
    """The `tests` result made from what `merge.try_merge` returned, or None when the merge never ran the test
    command (no test command, a safety refusal, a conflict, nothing new to merge). A test command that ran past
    its limit is a fail of the check. `log_start` is the byte of the log where this run's output begins."""
    passed = merge_result.get("tests_passed")
    reason = str(merge_result.get("reason") or "")
    if passed is True:
        return {"kind": "tests", "passed": True, "line": "the run's test command passed"}  # stand-in words (picks page)
    if passed is False:
        why = last_line(log_path, log_start)
        line = f"the run's test command failed: {why}" if why else "the run's test command failed"  # stand-in words (picks page)
        return {"kind": "tests", "passed": False, "line": line}
    if passed is None and reason.startswith("the tests ran past"):
        return {"kind": "tests", "passed": False,
                "line": f"the run's test command ran past {timeout_min} minutes"}  # stand-in words (picks page)
    return None


# ---- the demo steps that show a part -------------------------------------------------------

class CheckError(Exception):
    """One plain line saying why the demo steps of a part could not be read. `quiet` is True when the copy simply
    has no demo (a project with no demo is normal), so the caller says nothing."""

    def __init__(self, line: str, quiet: bool = False):
        super().__init__(line)
        self.quiet = quiet


def demo_steps(copy_dir, part_id: str, idea: str | None) -> list[dict]:
    """The steps of the idea's current demo that show the part, in the demo's order: `[{"id", "n", "title"}]`
    (`n` the step's number, `title` its words). The graph is read read-only and closed. A copy whose kinds have
    no Demo, an idea with no current demo, or a read that fails raises `CheckError`."""
    import relate
    from gatekeeper import demostate
    from gatekeeper.copy import Copy, CopyError
    try:
        copy = Copy.open(copy_dir)
    except CopyError as e:
        raise CheckError(str(e)) from None
    if not all(k in copy.kinds.fields for k in ("Demo", "DemoStep", "Run")):
        raise CheckError(f"{copy.name} has no demo kinds", quiet=True)
    try:
        conn = relate.connect(str(copy.graph_dir), read_only=True)
    except Exception as e:
        raise CheckError(f"the demo steps could not be read ({type(e).__name__})") from None  # stand-in words (picks page)
    try:
        try:
            steps = demostate._Graph(demostate.Reader(conn), idea).steps
        except demostate.DemoStateError as e:
            text = str(e)
            raise CheckError(text, quiet=("has no demo" in text or "has no idea yet" in text)) from None
        except relate.Error as e:
            raise CheckError(f"the demo steps could not be read ({type(e).__name__})") from None  # stand-in words (picks page)
    finally:
        conn.close()
    return [{"id": s["id"], "n": s["number"], "title": s["text"]} for s in steps
            if any(p["id"] == part_id for p in s["parts"])]


def _shown(title) -> str:
    text = " ".join(str(title or "").split())
    return text[:TITLE_MAX]


def _note(line: str) -> dict:
    return {"kind": "note", "passed": None, "line": line}


@dataclass
class StepPlan:
    """What to run for a part (`runs`: each demo step that shows it and has a test, in the demo's order, as
    `(step, Test)`) and the notes to show (`notes`). `test_cmd` is the run's test command, which a step with the
    same command does not run again; `copy` is the kit copy whose keys the sandbox denies."""
    runs: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    test_cmd: str | None = None
    copy: Path | None = None

    def run(self, tree: Path, log_path: Path, poll=None) -> list[dict]:
        """The `more_checks` callable for `merge.try_merge`: the notes first, then one `step` result for each
        step that has a test, one test at a time, in the merged tree."""
        results = list(self.notes)
        for step, test in self.runs:
            results.append(self._one(step, test, Path(tree), Path(log_path), poll))
        return results

    def _one(self, step: dict, test, tree: Path, log_path: Path, poll) -> dict:
        n, title = step["n"], _shown(step["title"])
        base = {"kind": "step", "step": step["id"], "n": n, "title": step["title"], "exit_code": ""}
        if self.test_cmd and test.run.strip() == str(self.test_cmd).strip():
            return {**base, "passed": True, "result": "same as the test command", "seconds": 0.0,
                    "line": f"demo step {n} (\u201c{title}\u201d): its test is the run's test command, which passed"}  # stand-in words (picks page)
        try:
            start = log_path.stat().st_size
        except OSError:
            start = 0
        began = time.monotonic()
        ok = merge.run_boxed(test.run, tree, test.limit / 60, log_path, poll, copy=self.copy,
                             extra_env={"DEMO_TEST_STEP": step["id"], "DEMO_TEST_CHECKOUT": str(tree),
                                        "CI": "1", "RELATE_NO_BROWSER": "1"})
        seconds = round(time.monotonic() - began, 1)
        if ok is True:
            return {**base, "passed": True, "result": "passed", "seconds": seconds,
                    "line": f"demo step {n} (\u201c{title}\u201d): its test passed in {seconds} s"}  # stand-in words (picks page)
        if ok is None:
            return {**base, "passed": False, "result": "timed out", "seconds": seconds,
                    "line": f"the test of demo step {n} (\u201c{title}\u201d) ran past its limit of {test.limit} s"}  # stand-in words (picks page)
        why = last_line(log_path, start)
        line = f"the test of demo step {n} (\u201c{title}\u201d) failed" + (f": {why}" if why else "")  # stand-in words (picks page)
        return {**base, "passed": False, "result": "failed", "seconds": seconds, "line": line}


def step_plan(copy_dir, project: Path, part_id: str, idea: str | None, test_cmd: str | None) -> StepPlan:
    """The `StepPlan` for a part. The tests come from the project's own folder only (`demotests.load_tests`),
    never from the helper's branch or the merged tree, so a helper cannot change its own check."""
    plan = StepPlan(test_cmd=test_cmd, copy=Path(copy_dir))
    if not switches.is_on(demotests.SWITCH, copy_dir):
        plan.notes.append(_note("the demo tests are switched off here, so no demo step test was run"))  # stand-in words (picks page)
        return plan
    try:
        steps = demo_steps(copy_dir, part_id, idea)
    except CheckError as e:
        if not e.quiet:
            plan.notes.append(_note(str(e)[:LINE_MAX]))
        return plan
    if not steps:
        return plan
    try:
        tests = demotests.load_tests(project)
    except demotests.DemoTestsError as e:
        if not tests_file_missing(project):
            plan.notes.append(_note(str(e)[:LINE_MAX]))
            return plan
        for s in steps:
            plan.notes.append(_note(f"demo step {s['n']} (\u201c{_shown(s['title'])}\u201d) shows this part but this project has no demo-tests/tests.toml, so its test was not run"))  # stand-in words (picks page)
        return plan
    for s in steps:
        test = tests.get(s["id"])
        if test is None:
            plan.notes.append(_note(f"demo step {s['n']} (\u201c{_shown(s['title'])}\u201d) has no test in demo-tests/tests.toml"))  # stand-in words (picks page)
        else:
            plan.runs.append((s, test))
    return plan


def tests_file_missing(project) -> bool:
    """Whether the project has no tests file at all (as against one that cannot be read)."""
    return not demotests.tests_path(project).exists()


# ---- reading a list of results -------------------------------------------------------------

def passed(results) -> bool:
    """True when no result has `passed` False."""
    return not any(r.get("passed") is False for r in results or [])


def failing_lines(results) -> list[str]:
    """The `line` of each result with `passed` False, in order."""
    return [str(r.get("line", "")) for r in results or [] if r.get("passed") is False]


def count_passed(results) -> int:
    """How many results of kind `tests` or `step` have `passed` True."""
    return sum(1 for r in results or [] if r.get("kind") in ("tests", "step") and r.get("passed") is True)
