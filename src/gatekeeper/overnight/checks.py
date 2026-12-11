"""The run's own check of a part before it counts as done, behind the switch `done_checks`. The run's test
command, the test of each demo step that shows the part and the files the helper's report names against its
branch's changes each make a result; the results of one check are a round, saved in the helper's `record.json`
as `checks` (the record's shape is in `docs/overnight.md`, "The run checks "done" itself").

The module has three parts. The readers of a helper's report and the first results: the switch (`on`), the
`CHANGED:` lines (`changed_lines`), the file comparison (`files_check`) and the result of the run's own test
command (`tests_result`). The demo steps that show a part (`demo_steps`, `step_plan`) and `StepPlan`, which runs
their tests inside the pending merge; `passed`, `failing_lines` and `count_passed` read a list of results. The
runner's one place: `more_for` before the merge and `after_merge` after it make the round, save it, and either
let the part count as done, send it back to the same helper once (`send_back`) or give it back (`give_back`)."""
from __future__ import annotations

import contextlib
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from gatekeeper import actions, client, demotests, hooks, signins, switches, talkrecords

from . import cards, claude, codex, layout, merge, procs, safety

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
    done = merge._git(Path(project), "diff", "--name-only", "--no-renames", "-z", start, tip, read=True,
                      timeout=merge.GIT_TIMEOUT)  # -z: paths exactly, not quoted and escaped
    if done.returncode != 0:
        if getattr(done, "timed_out", False):
            why = "timed out"  # stand-in words (picks page)
        else:
            lines = [x for x in (done.stderr or done.stdout).strip().splitlines() if x.strip()]
            why = lines[-1].strip()[:LINE_MAX] if lines else "timed out"  # stand-in words (picks page)
        return {"kind": "note", "passed": None,
                "line": f"its changes could not be read, so the files its report names were not compared ({why})"}  # stand-in words (picks page)
    diff = [x for x in done.stdout.split("\0") if x]
    missing = [p for p in named if not _touched(p, diff)]
    if not missing:
        n = len(named)
        line = (f"the {n} file its report names is in its branch's changes" if n == 1  # stand-in words (picks page)
                else f"the {n} files its report names are all in its branch's changes")  # stand-in words (picks page)
        return {"kind": "files", "passed": True, "named": named, "not_touched": [], "line": line}
    shown = ", ".join(missing[:NAMES_SHOWN])
    if len(missing) > NAMES_SHOWN:
        shown += f" and {len(missing) - NAMES_SHOWN} more"  # stand-in words (picks page)
    return {"kind": "files", "passed": False, "named": named, "not_touched": missing,
            "line": f"your report names {shown}, which your branch does not change"}  # stand-in words (picks page)


# ---- the run's own test command ------------------------------------------------------------

def last_line(log_path: Path, start: int = 0, copy=None) -> str:
    """The last non-empty line written to the file from byte `start` on, leaving out the `$ ` header lines and
    the `[stopped: ...]` lines; UTF-8 with replacement, control characters dropped, at most 200 characters;
    "" when there is none. The stored token and the keys of the kit's `copy` are hidden in it exactly as
    `safety.hide_in_file` hides them in the merge's log."""
    try:
        with open(log_path, "rb") as log:
            log.seek(max(0, int(start)))
            text = log.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    token = safety.stored_token()
    pairs = [(t, "[key]") for t in safety.key_texts(copy)] + ([(token, "[token]")] if token else [])
    for secret, marker in sorted(pairs, key=lambda p: -len(p[0])):
        text = text.replace(secret, marker)
    for line in reversed(text.splitlines()):
        line = _CONTROL.sub("", line).strip()
        if line and not line.startswith(("$ ", "[stopped:")):
            return line[:LINE_MAX]
    return ""


def tests_result(merge_result: dict, log_path: Path, timeout_min, log_start: int = 0, copy=None) -> dict | None:
    """The `tests` result made from what `merge.try_merge` returned, or None when the merge never ran the test
    command (no test command, a safety refusal, a conflict, nothing new to merge). A test command that ran past
    its limit is a fail of the check. `log_start` is the byte of the log where this run's output begins; `copy` is
    the kit copy whose keys the line hides."""
    passed = merge_result.get("tests_passed")
    reason = str(merge_result.get("reason") or "")
    if passed is True:
        return {"kind": "tests", "passed": True, "line": "the run's test command passed"}  # stand-in words (picks page)
    if passed is False:
        why = last_line(log_path, log_start, copy)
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
        why = last_line(log_path, start, self.copy)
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


def last_round(record: dict) -> dict | None:
    """The newest round of a record's `checks`; None when the record has none."""
    rounds = [r for r in (record or {}).get("checks") or [] if isinstance(r, dict)]
    return rounds[-1] if rounds else None


def summary_view(record: dict) -> dict | None:
    """What the morning summary keeps of a record's `checks` (None when there are none)."""
    rounds = [r for r in (record or {}).get("checks") or [] if isinstance(r, dict)]
    if not rounds:
        return None
    last = rounds[-1]
    results = last.get("results") or []
    return {"rounds": len(rounds), "passed": bool(last.get("passed")), "tests_passed": count_passed(results),
            "failing": [str(x) for x in last.get("failing") or []],
            "sent_back": any(r.get("then") == "sent-back" for r in rounds),
            "then": last.get("then"),
            "notes": [str(r.get("line", "")) for r in results if r.get("kind") == "note"],
            "given_back": record.get("given_back") or None}


def route_view(record: dict) -> dict | None:
    """What the Agents screen's route says of a record's `checks` (None when there are none)."""
    view = summary_view(record)
    if view is None:
        return None
    return {k: view[k] for k in ("passed", "tests_passed", "failing", "given_back")}


# ---- the runner's one place: the round made at the merge ------------------------------------

class More:
    """The `more_checks` callable for one merge (`more_for`): it runs the part's demo steps in the merged tree and
    keeps what the round needs when it never ran (`files_result`, `plan`). `results` is set once it has run;
    `log_start` is where the helper's test log was when the merge began."""

    def __init__(self, files_result: dict, plan: StepPlan, log_start: int):
        self.files_result, self.plan, self.log_start = files_result, plan, log_start
        self.results: list[dict] | None = None

    def __call__(self, tree, log_path, poll=None) -> list[dict]:
        self.results = [self.files_result, *self.plan.run(tree, log_path, poll)]
        return self.results


def more_for(night, record: dict) -> More:
    """What the merge of this helper's branch checks besides the run's test command: the files its last message
    names against its branch's changes, and the demo steps that show the part. Never raises: a check that cannot
    be set up is a `note` result."""
    paths = night.run.helper(int(record["n"]))
    part_id = str((record.get("part") or {}).get("id") or "")
    try:
        files = files_result_of(night, record)
    except Exception as error:  # the report of a helper that cannot be read must not stop the night
        files = _note(f"its changes could not be compared with its report ({type(error).__name__})")  # stand-in words (picks page)
    try:
        plan = step_plan(night.kit.copy, night.kit.project, part_id, night.settings.get("idea"),
                         night.settings.get("test"))
    except Exception as error:
        plan = StepPlan(notes=[_note(f"the demo steps could not be read ({type(error).__name__})")],  # stand-in words (picks page)
                        test_cmd=night.settings.get("test"), copy=Path(night.kit.copy))
    try:
        log_start = (paths.root / "tests.txt").stat().st_size
    except OSError:
        log_start = 0
    return More(files, plan, log_start)


def files_result_of(night, record: dict) -> dict:
    named = changed_lines(night.last_message(record))
    start, tip = night.start_of(record), merge.branch_tip(night.kit.project, record["branch"])
    if named and not (start and tip):
        return _note("its changes could not be read, so the files its report names were not compared")  # stand-in words (picks page)
    return files_check(night.kit.project, start, tip, named)


def _count_text(n: int) -> str:
    return f"{n} test passed" if n == 1 else f"{n} tests passed"  # stand-in words (picks page)


def after_merge(night, record: dict, result: dict, more: More) -> bool:
    """Makes the round for a merge just tried, saves it in the record as `checks`, tells the run's log, and decides
    what happens to the part. Returns True when the helper was sent back (it is running again: the caller returns
    its record at once), False otherwise."""
    n, part = int(record["n"]), record.get("part") or {}
    paths = night.run.helper(n)
    results: list[dict] = []
    own = tests_result(result, paths.root / "tests.txt", night.settings.get("test_timeout_min", 20), more.log_start,
                       night.kit.copy)
    if own is not None:
        results.append(own)
    results += more.results if more.results is not None else [more.files_result, *more.plan.notes]
    checks = record.setdefault("checks", [])
    rnd = {"round": len(checks) + 1, "at": layout.utc_now(), "passed": passed(results), "results": results,
           "failing": failing_lines(results), "then": "merged" if result.get("merged") else "not-merged"}
    checks.append(rnd)
    label = f"helper {n:02d} ({part.get('title', '')})"  # stand-in words (picks page)
    if rnd["passed"]:
        night.say(f"{label}: checked: {_count_text(count_passed(results))}")  # stand-in words (picks page)
        if not record.get("merge") and (on_disk := (layout.read_json(paths.record) or {}).get("merge")):
            record["merge"] = on_disk  # read, then update: a person's merge on disk stays
        layout.write_json(paths.record, record)
        return False
    headline = rnd["failing"][0] if rnd["failing"] else "a check failed"  # stand-in words (picks page)
    night.say(f"{label}: check failed: {headline}")  # stand-in words (picks page)
    if result.get("card_question"):  # a refusal a person must look at: the helper is not started again on it
        rnd["not_sent_back"] = "the merge was refused for safety"  # stand-in words (picks page)
        rnd["then"] = "given-back"
    else:
        rnd["then"] = "sent-back"
        if send_back(night, record, rnd):
            return True
        if rnd["then"] == "merged":  # a person merged the branch from the Agents screen meanwhile
            return False
        rnd["then"] = "given-back"
    give_back(night, record, rnd)
    return False


NOTE_FOLDER = "all-nighter-notes"
GIVEN_BACK_WHY = "the run's own check failed, so a person decides who takes the part"  # stand-in words (picks page)
TALK_CUTS = ((200, 60), (100, 40), (50, 30), (20, 20))  # how much of the headline line and of the title the Talk line keeps, tried in order


def note_path(part_id) -> str:
    return f"{NOTE_FOLDER}/{re.sub(r'[^A-Za-z0-9_-]', '', str(part_id)) or 'part'}.md"


def note_where(note: str, commit: str | None, branch: str) -> str:
    """Where a person finds the note: on the branch when it was committed, else only in the helper's folder."""
    return f"{note} on {branch}" if commit else f"{note} in the helper's folder, not committed"  # stand-in words (picks page)


def note_text(part: dict, record: dict, rnd: dict, made: list[dict], tip: str | None, project) -> str:
    title, branch = part.get("title", ""), record.get("branch", "")
    if rnd.get("round", 2) >= 2:
        failed = "The check failed twice, so the part was given back."  # stand-in words (picks page)
    else:
        why = rnd.get("not_sent_back") or "it could not be sent back"  # stand-in words (picks page)
        failed = f"The check failed once, and the run did not send it back: {why}, so the part was given back."  # stand-in words (picks page)
    lines = [f"# {title}: given back", "",  # stand-in words (picks page)
             f"The run checked this part before counting it done. {failed}", "",  # stand-in words (picks page)
             "What failed:"]  # stand-in words (picks page)
    lines += [f"- {line}" for line in rnd.get("failing") or ["a check failed"]]  # stand-in words (picks page)
    lines += ["",
              f"What is finished: the work committed on {branch} (last commit {(tip or 'none')[:8]}).",  # stand-in words (picks page)
              "What is left: make the check above pass.",  # stand-in words (picks page)
              f"Where the work is: branch {branch}, in {project}.", "",  # stand-in words (picks page)
              "Every check the run made:"]  # stand-in words (picks page)
    for one in made:
        for result in one.get("results") or []:
            lines.append(f"- round {one.get('round')}: {result.get('line', '')}")  # stand-in words (picks page)
    return "\n".join(lines) + "\n"


def write_note(night, record: dict, rnd: dict) -> tuple[str | None, str | None, str | None]:
    """Writes the note file in the helper's worktree and commits it on the part's branch. Returns (the note's path
    in the branch, or None when no note was written; the commit id or None; why it was not committed or None)."""
    part = record.get("part") or {}
    worktree = Path(record.get("worktree") or "")
    rel = note_path(part.get("id"))
    if not worktree.is_dir():
        return None, None, "its folder is gone, so no note was written"  # stand-in words (picks page)
    tip = merge.branch_tip(night.kit.project, record.get("branch", ""))
    file = worktree / rel
    for link in (file.parent, file):  # a link a helper left would send the note, written by the run, outside its folder
        if link.is_symlink():
            return None, None, "a link stands where the note goes, so no note was written"  # stand-in words (picks page)
    text = note_text(part, record, rnd, record.get("checks") or [rnd], tip, night.kit.project)
    temp = fd = None
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        # the folder is opened once, without following a link, and every step below goes through that handle: a folder
        # swapped for a link after the check above cannot send the note outside, and the name `file.parent` is not used again
        fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        # the text goes into a new file of the run's own, then a rename puts it in place: opening the note path itself
        # would wait for ever on a named pipe and write through a hard link to a file outside the folder
        temp = f".{file.name}.{os.urandom(6).hex()}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(temp, flags, 0o644, dir_fd=fd), "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(temp, file.name, src_dir_fd=fd, dst_dir_fd=fd)
        temp = None
    except OSError as error:
        return None, None, f"the note could not be written: {error}"  # stand-in words (picks page)
    finally:
        if temp is not None and fd is not None:
            with contextlib.suppress(OSError):
                os.unlink(temp, dir_fd=fd)
        if fd is not None:
            os.close(fd)
    held: list[str] = []
    failed: list[str] = []
    keyed: list[str] = []
    commit = merge.commit_wip(worktree, f"{layout.DISPLAY}: {part.get('title', '')} given back (helper {record['n']})",  # stand-in words (picks page)
                              held, failed, keyed)
    if commit is None:
        return rel, None, (failed[0] if failed else "git had nothing new to commit")  # stand-in words (picks page)
    return rel, commit, None


def talk_line(part: dict, headline: str, note: str | None, branch: str, committed: bool = True) -> str:
    """The one sentence for the team: the headline line is cut first, then the title."""
    title = " ".join(str(part.get("title", "")).split()) or str(part.get("id", ""))
    headline = " ".join(headline.split())
    for head_max, title_max in TALK_CUTS:
        t = title if len(title) <= title_max else title[:title_max - 1].rstrip() + "…"
        h = headline if len(headline) <= head_max else headline[:head_max - 1].rstrip() + "…"
        line = (f"“{t}” was given back: the run's check of its work failed ({h}). "  # stand-in words (picks page)
                + (f"Its note is {note_where(note, committed, branch)}." if note else "No note was written."))  # stand-in words (picks page)
        if len(line) <= talkrecords.SENTENCE_MAX:
            return line
    return line[:talkrecords.SENTENCE_MAX - 1].rstrip() + "…"


def tell_talk(night, record: dict, headline: str, note: str | None, committed: bool = True) -> None:
    """One `says` turn for the team. A failure is one log line; it never stops the night."""
    n, part = int(record["n"]), record.get("part") or {}
    try:
        if not switches.is_on("talk", night.kit.copy):
            return
        copy = Path(night.kit.copy)
        name = client.copy_name(copy)
        if name is None:
            raise talkrecords.TalkRecordError(f"{copy} is not a copy folder")  # stand-in words (picks page)
        title = str(part.get("title", "")) or str(part.get("id", ""))
        session = record.get("session")
        if session:
            rests = [{"kind": "Agent", "item": hooks.agent_item_id(name, str(session)),
                      "line": f"{session} worked on “{title}”."[:talkrecords.LINE_MAX]}]  # stand-in words (picks page)
        else:
            rests = [{"kind": "Choice", "item": str(part.get("id", "")), "line": f"The part “{title}”."[:talkrecords.LINE_MAX]}]  # stand-in words (picks page)
        turn = {"at": layout.utc_now(), "by": "", "asked": "", "answered": True,
                "sentences": [{"text": talk_line(part, headline, note, str(record.get("branch", "")), committed), "rests": [0]}],
                "rests_on": rests, "drafted": "", "version": ""}
        turn_id = (f"{actions.id_prefix(talkrecords.KIND, name)}"
                   f"{hooks.sha16('given back', night.run.root.name, str(n))}")
        try:
            talkrecords.record_turn(copy, turn_id, turn, "", kind="says", mentions=[str(part.get("id", ""))])
        except talkrecords.TalkRecordError as error:
            if "already recorded" not in str(error):
                raise
    except Exception as error:  # telling the team is a help; it never stops the night
        night.say(f"helper {n:02d}: the team could not be told in Talk: {error}")  # stand-in words (picks page)


def give_back(night, record: dict, rnd: dict) -> None:
    """The part goes back to the team: it ends `checks-failed` and is not started again tonight. Its work stays on
    its branch with a note file saying what failed; a card goes to the morning summary and one line to Talk."""
    n, part = int(record["n"]), record.get("part") or {}
    headline = rnd["failing"][0] if rnd.get("failing") else "a check failed"  # stand-in words (picks page)
    with _merge_held(night):  # one hold from the check to the record write: a click's merge lands before it or after it
        if _merged_meanwhile(night.run.helper(n), record, rnd):  # a person's merge is never given back or wiped
            return
        rnd["then"] = "given-back"
        record["end_reason"] = "checks-failed"
        night.skipped.add(part.get("id"))
        before = record.get("given_back") or {}
        if before.get("note"):  # given back again: the first note and its commit stay, no second note is written
            note, commit, why = before["note"], before.get("commit"), None
        else:
            note, commit, why = write_note(night, record, rnd)  # a quick git commit in the helper's folder
        if why:
            night.say(f"helper {n:02d}: the note was not committed: {why}")  # stand-in words (picks page)
        if commit:
            record["wip_commit"] = commit
        record["given_back"] = {"note": note, "commit": commit, "line": headline}
        on_disk = layout.read_json(night.run.helper(n).record) or {}
        if on_disk.get("merge"):
            record["merge"] = on_disk["merge"]
        layout.write_json(night.run.helper(n).record, record)
    label = f"helper {n:02d} ({part.get('title', '')})"  # stand-in words (picks page)
    night.say(f"{label}: given back: {headline}")  # stand-in words (picks page)
    title, branch = part.get("title", ""), record.get("branch", "")
    question = f"“{title}” was given back: the run's check of its work failed ({headline}). Who takes it?"  # stand-in words (picks page)
    where = f"note {note_where(note, commit, branch)}" if note else "no note was written"  # stand-in words (picks page)
    evidence = f"{where}; {'; '.join(rnd.get('failing') or [headline])}"  # stand-in words (picks page); the cards cut is EVIDENCE_MAX
    made = cards.save(night.run, [cards._card(part, n, question, evidence, GIVEN_BACK_WHY, "checks", None)])
    night.say(f"{label}: {f'note {note_where(note, commit, branch)}' if note else 'no note was written'}, "  # stand-in words (picks page)
              f"{'a card for a person' if made else 'its card was already made'}")  # stand-in words (picks page)
    tell_talk(night, record, headline, note, bool(commit))


def resume_message(failing: list[str]) -> str:
    lines = ["The run checked your part before counting it done, and this did not pass:"]  # stand-in words (picks page)
    lines += [f"- {line}" for line in failing]
    lines.append("Fix it in this same folder, then end as before: the DONE-WHEN lines when your part has a list, "  # stand-in words (picks page)
                 "and one CHANGED: <path> line for each file you changed. "  # stand-in words (picks page)
                 "The run sends a part back only once: if a check fails again, the part goes back to the team.")  # stand-in words (picks page)
    return "\n".join(lines)


def claude_resume_argv(argv: list[str], message: str) -> list[str] | None:
    """The record's own argument list with the message in place of the prompt and `--resume` in place of
    `--session-id` (same session, model, sandbox settings, deny list and turn limit); None when it has no `-p`."""
    out = list(argv)
    if "-p" not in out or out.index("-p") + 1 >= len(out):
        return None
    out[out.index("-p") + 1] = message
    out = ["--resume" if a == "--session-id" else a for a in out]
    return out if "--resume" in out else None


def codex_resume_argv(argv: list[str], thread: str, message: str) -> list[str] | None:
    """`codex exec resume <thread> <flags> <message>` from the first start's argument list: `resume` takes
    neither `-s` nor `-C`, so those two go and the same sandbox comes back as `-c sandbox_mode="workspace-write"`;
    every other flag stays (the no-network setting, the hook trust, the model, a check's stand-in model)."""
    if "exec" not in argv:
        return None
    at = argv.index("exec")
    flags, skip = [], False
    for word in argv[at + 1:-1]:  # the last word is the prompt (a placeholder in the record)
        if skip:
            skip = False
        elif word in ("-s", "-C"):
            skip = True
        else:
            flags.append(word)
    return [*argv[:at], "exec", "resume", thread, *flags, "-c", 'sandbox_mode="workspace-write"', message]


def _merge_held(night):
    """The run's merge lock (the one `Night.end_helper` passes to `merge.try_merge` and the Agents screen's Merge
    click takes), for a short step that reads or writes the helper's record, and for the give-back's note commit. The runner never holds it when
    `send_back` or `give_back` is called. A night with no integration worktree has nothing to wait for."""
    tree = (getattr(night, "data", None) or {}).get("integration_worktree")
    return merge.merge_lock(Path(tree)) if tree else contextlib.nullcontext()


def _merged_meanwhile(paths, record: dict, rnd: dict) -> bool:
    """True when the record on disk holds a `merge` (the Agents screen's Merge click won): the part is done, so
    the round's `then` is `merged`, the record in memory takes that `merge`, and the record on disk keeps it with
    this round's `checks`. The caller holds `_merge_held`."""
    on_disk = layout.read_json(paths.record) or {}
    if not on_disk.get("merge"):
        return False
    record["merge"] = on_disk["merge"]
    rnd["then"] = "merged"
    layout.write_json(paths.record, {**on_disk, "checks": record.get("checks") or on_disk.get("checks")})
    return True


def _off_reason(night, program: str) -> str:
    """Why the helper's program cannot be started again: its own usage limit only when that program's limit flag
    is set, else the run's settings, else Codex being off for another reason."""
    if getattr(night, f"{program}_limit", False):
        return "the helper's program hit its usage limit"  # stand-in words (picks page)
    if not night.settings.get(program, program == "claude"):
        return f"the run's settings do not use {program.capitalize()}"  # stand-in words (picks page)
    if program == "codex" and night.no_codex:
        return "Codex helpers are off for the rest of the night"  # stand-in words (picks page)
    return "the helper's program is not available"  # stand-in words (picks page)


def send_back(night, record: dict, rnd: dict) -> bool:
    """Resumes the same helper once with the failing lines. Only for the first round, while the run is not
    stopping, in the run's own runner (a `stop` on a dead run or a page server never starts a process), for
    a helper whose program can still be started (not one at its usage limit, not Codex when its hooks or settings
    changed) and whose branch no person has merged meanwhile. The record is read from disk first, and again under
    the merge lock together with the start, so the Agents screen's Merge click either finishes before the start
    (the part is done, nothing is started) or finds the helper running and refuses. Returns False when it did not;
    the reason is then in `rnd["not_sent_back"]` (the caller gives the part back), or `rnd["then"]` is `merged`
    (nothing is given back)."""
    if rnd.get("round") != 1:
        return False
    n, part = int(record["n"]), record.get("part") or {}
    paths = night.run.helper(n)
    with _merge_held(night):
        if _merged_meanwhile(paths, record, rnd):
            return False
    if night.data.get("runner_pid") != os.getpid():
        return _not_sent(rnd, "this is not the run's own process")  # stand-in words (picks page)
    night.look_for_stop()
    if night.stop_reason is not None:
        return _not_sent(rnd, "the run is stopping")  # stand-in words (picks page)
    program = record.get("program") or "claude"
    if program not in night.programs():
        return _not_sent(rnd, _off_reason(night, program))
    signin = None
    if record.get("signin"):  # the helper started under one of the laptop's sign-ins: it is resumed under the same one
        signin = _signin_of(night, record, program)
        if signin is None:
            return _not_sent(rnd, "the sign-in it started under cannot be found, so it is not resumed on another account")  # stand-in words (picks page)
    message = resume_message(rnd["failing"])
    worktree = Path(record["worktree"])
    try:
        if not worktree.is_dir():
            return _not_sent(rnd, "its folder is gone")  # stand-in words (picks page)
        if program == "codex":
            ok, _line = codex.verify_hooks(night.kit, worktree)
            if not ok or night.hook_tampered(record):
                return _not_sent(rnd, "the helper's hooks or Codex settings changed")  # stand-in words (picks page)
            thread = record.get("session") or codex.thread_id(paths)
            if not thread:
                return _not_sent(rnd, "it has no session to resume")  # stand-in words (picks page)
            argv = codex_resume_argv(list(record.get("argv") or []), thread, message)
            env = codex.helper_env({**night.environ, **signins.environ_for(signin)} if signin else night.environ)
        else:
            if not record.get("session"):
                return _not_sent(rnd, "it has no session to resume")  # stand-in words (picks page)
            argv = claude_resume_argv(list(record.get("argv") or []), message)
            env = claude.helper_env({**night.environ, **signins.environ_for(signin)} if signin else night.environ,
                                    night.settings.get("claude_cmd") or "claude", signin)
        if argv is None:
            return _not_sent(rnd, "its first start cannot be resumed")  # stand-in words (picks page)
        with _merge_held(night):  # the start and the record that marks it running are one step for a Merge click
            if _merged_meanwhile(paths, record, rnd):  # the Merge click won the race: the part is done
                return False
            (paths.root / "prompt-2.md").write_text(message + "\n", encoding="utf-8")
            old = paths.root / "exit-1.json"  # the new process's end is read from a fresh exit.json
            if paths.exit.exists():
                os.replace(paths.exit, old)
            try:
                pid = procs.spawn_stamped(argv, worktree, env, paths)
            except Exception:
                if old.exists() and not paths.exit.exists():
                    os.replace(old, paths.exit)
                (paths.root / "prompt-2.md").unlink(missing_ok=True)
                raise
            shown = [("(the prompt: prompt-2.md)" if a == message else a) for a in argv] if program == "codex" else argv  # stand-in words (picks page)
            fields = dict(pid=pid, ended_at=None, end_reason=None, exit_code=None, argv=shown, resumed_at=layout.utc_now())
            record.update(fields)
            layout.write_json(paths.record, {**(layout.read_json(paths.record) or record), **fields,
                                             "checks": record.get("checks")})
    except Exception as error:  # a helper that cannot be resumed is given back, never a stopped night
        return _not_sent(rnd, f"it could not be started again ({type(error).__name__})")  # stand-in words (picks page)
    night.say(f"helper {n:02d} ({part.get('title', '')}): sent back once: "  # stand-in words (picks page)
              f"{rnd['failing'][0] if rnd['failing'] else 'a check failed'}")  # stand-in words (picks page)
    return True


def _signin_of(night, record: dict, program: str) -> dict | None:
    """The sign-in entry (`signins.load`'s shape) the helper's record names (by its id), or None when it is no longer
    in the laptop's signins file, is for another program or has no folder. The start finds it the same way."""
    wanted = (record.get("signin") or {}).get("id")
    try:
        entries = signins.load(night.kit.home)
        copy = client.copy_name(night.kit.copy) or ""
    except (signins.SignInError, OSError):
        return None
    for entry in entries:
        if (entry.get("tool") == program and entry.get("folder") and entry.get("label")
                and signins.signin_id(copy, entry["tool"], entry["label"]) == wanted):
            return entry
    return None


def _not_sent(rnd: dict, reason: str) -> bool:
    """Says why the helper was not sent back (the note file and the record's round hold it) and returns False."""
    rnd["not_sent_back"] = reason
    return False
