"""The run's own check of a part before it counts as done, behind the switch `done_checks` (`docs/overnight.md`).

Today a helper's `DONE-WHEN <k>: PASS - <proof>` lines are its own words. With the switch on the runner also
checks: the run's own test command (the one the merge runs, never a second time), the test of each demo step
that shows the part, and the files the helper's last message names (`CHANGED: <path>` lines) against what its
branch changed. Each check makes a result (the shapes are in the build's `common.md`; they are saved in the
helper's `record.json` as `checks`). This half holds the switch, the readers of the report and the results the
merge's own run and the file comparison make; `passed`, `failing_lines` and `count_passed` read a list of them."""
from __future__ import annotations

import re
from pathlib import Path

from gatekeeper import switches

from . import merge, safety

SWITCH = "done_checks"
PATHS_MAX = 200
PATH_MAX = 300
LINE_MAX = 200
NAMES_SHOWN = 5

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
