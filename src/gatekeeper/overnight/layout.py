"""The run folder: where an All-Nighter run keeps everything, and the shapes of its files.

A run lives in `<kit home>/overnight/<run id>/` (the run id is the UTC start time, `YYYYMMDD-HHMMSS`):

    run.json            settings and state of the run
    heartbeat.jsonl     one line every 30 seconds while the run lives (a thread of its own, so a long step leaves no gap)
    log.txt             one line per thing the run did: `<UTC> <line>`
    merges.jsonl        one line per merge tried
    usage.jsonl         one line per usage reading
    cards/<id>.json    one file per call that goes to a person
    helpers/<nn>/       one folder per helper (record.json, stream.txt, stderr.txt, exit.json, prompt.md)
    worktrees/          each helper's worktree, and the integration worktree
    summary.txt, summary.json   the morning summary
    demo-start.json, demo-end.json   the read-only demo check at the start and the end
    stop-request.json   written by `all-nighter stop` for a run whose process is not answering

The 'done when' lists are not in a run folder: `<kit home>/overnight/done-when/<part id>.json` (see `donewhen`).

run.json:
    {"id", "display_name", "project", "home", "copy", "mode", "person",
     "settings": {"parts": [{"id","title"}], "until" (UTC ISO),
                  "cap": {"kind": "percent"|"hours", "value": number},
                  "test": str|null, "test_timeout_min": int, "codex": bool, "helpers": int,
                  "model": str, "idea": str|null, "claude_cmd": str, "codex_cmd": str, "modal": bool,
                  "claude": bool (Claude helpers may start: a stored token or a stand-in),
                  "done_when": {part id: [item]} (the accepted 'done when' list of each picked part that has one),
                  "takes_next": true (only in a run with no --parts: it takes the plan's next ready parts itself)},
     "started_at", "runner_pid", "runner_started" (when that process began, as `ps` shows it: the helpers' wrappers
     stop their helper when the pair is gone), "caffeinate_pid", "base_branch", "base_commit",
     "integration_branch", "integration_worktree", "stopped_at",
     "stop_reason" (null|"stop-time"|"cap"|"no-parts"|"stopped"|"error"), "notes": [str],
     "took": [{"id","title","handout","why","by"}] (takes-next run: the parts it took, in order; "by" is "" for the program),
     "stop_cause" (only with stop_reason "cap": "usage-cap" the person's cap, "claude-limit" or "codex-limit" a limit of the
                   program's own, as the summary says them),
     "boot_at_start" (the laptop's boot time when the run started; a helper's left-over processes are stopped only
                    while it is unchanged),
     "refs_at_start": {ref: commit} (every ref of the repo outside `refs/heads/overnight/<run id>/`, read at start),
     "ref_changes": [{"ref", "was" (commit|null), "now" (commit|null), "text"}] (refs that moved, appeared or went by the
                    stop; each is also a card),
     "usage_line" (the newest cap reading, for `status`), "usage_at" (when it changed),
     "not_started": {part id: {"title", "reason" (the latest `plan.why_not` line, or the fork line),
                    "at" (when that reason was first seen)}} (each picked part no helper has started on;
                    rewritten each time the runner looks, an entry goes when a helper starts on the part)}

helpers/<nn>/record.json:
    {"n", "part": {"id","title"}, "program": "claude"|"codex", "session", "branch", "worktree",
     "pid", "started_at", "ended_at",
     "end_reason" (null|"finished"|"needs-person"|"error"|"max-turns"|"stopped"|"cap"|"usage-line"|"near"|"stop-time"
                   |"dropped"|"claim-missing"|"checklist-failed"|"checks-failed"|"given-back"),
     "signin" (the work list: {"id","label"} of the sign-in a Handout gave the part to), "carried_from" ({"giveback",
     "branch","tip"}: the branch a carried part's worktree started from), "gave_back" ({"id","reason","by","note"}: a helper that
     could not finish, its part back on the open list), "given_back" ({"note","commit","line"}: the run's own check
     failed, the part is given back with a note file; `note` is null when no note was written and `commit` is null
     when none was made, so a note with a null `commit` is only in the helper's folder),
     "exit_code", "argv", "wip_commit", "merge": null|{"commit","at","tests_passed"},
     "hooks_json_sha256" (a Codex helper: the hash of its worktree's `.codex/hooks.json` at start; a change stops it),
     "hooks_check_failed" (true on a Codex helper the hooks check refused: Codex is off for the night, the part is not skipped),
     "given_done_when" ([item]: the list the helper was given, read by the end check; only when it had one),
     "done_when" (only when the part had an accepted list and the helper finished):
         {"all_passed": bool, "items": [{"k", "item", "passed": true|false|null (no line), "proof"}]},
     "drafted_done_when" (true when the helper's draft list was saved)}
    "checklist-failed": the helper finished but an item of its part's 'done when' list failed or had no
    line; the branch is not merged and the part is not tried again that night.
    "checks-failed": the run's own check of the part (`checks.py`, the switch `done_checks`) failed twice, or failed
    once and the helper could not be sent back (the round's `not_sent_back` says why), so the part was given back:
    the branch is not merged and the part is not tried again that night. The rounds are in `checks`; `resumed_at`
    is when the helper was sent back once.
    `argv` never holds a token.

helpers/<nn>/stream.txt: one line per stdout line of the helper: `<UTC with milliseconds>\\t<the raw line>`.
stderr.txt is the same for stderr. exit.json is `{"code", "at"}`, written by the wrapper when the helper ends.

cards/<id>.json:
    {"id", "part": {"id","title"}, "n", "question", "evidence",
     "why_person" (one line of the review's list),
     "source": "refused-call"|"helper-asked"|"left-out", "call": str|null, "at"}

merges.jsonl: {"n", "branch", "merged": bool, "commit": str|null, "tests_passed": bool|null, "reason", "at"}
usage.jsonl: {"at", "source": "claude"|"codex"|"hours", "kind", "value", "n"}
heartbeat.jsonl: {"at", "mono", "boot"}
stop-request.json: {"at", "by"}
"""
from __future__ import annotations

import json
import os
import shlex
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from gatekeeper import hooks, name
from gatekeeper.start import project_of

DISPLAY = name.DISPLAY_NAME
SCRIPT = Path(__file__).resolve().parents[3] / "all-nighter"
KIT_START = SCRIPT.parent / "start"
DEFAULT_TEST_TIMEOUT_MIN = 20   # minutes a merge's test command may take when the run is given no limit
MAX_HELPERS = 4                 # the most helpers at once a run or a laptop may have


def command(sub: str, project=None, home=None, idea=None) -> str:
    """A command written in full, the way the start lines write theirs: the script's full path, the
    sub-command, then `--project`, `--home` and `--idea` when the person gave them or the run holds them
    (`all-nighter` is not on the PATH)."""
    where = "".join(f" --{flag} {shlex.quote(str(value))}"
                    for flag, value in (("project", project), ("home", home), ("idea", idea)) if value)
    return f"{shlex.quote(str(SCRIPT))} {sub}{where}"


def parts_hint(errors, project=None, home=None, idea=None) -> str:
    """For an error that a part was not found: where the list of parts is (empty for any other error)."""
    if any(str(e).startswith("no part matches") for e in errors):
        return f". The parts you can pick are listed by {command('parts', project, home, idea)}"
    return ""


def no_kit_line(project) -> str:
    """The error for a project with no kit: what the kit is, and what to run or give instead."""
    # stand-in words (picks page)
    return (f"no kit on the project in {project}. The kit is All-Nighter and its hooks, which the kit's own start "
            f"program sets up in a project: in that folder, run {shlex.quote(str(KIT_START))}. If you meant another "
            f"project, give --project DIR or change into that project's folder first")


def not_running_line(project) -> str:
    """The error for a project whose gatekeeper is not running."""
    return (f"All-Nighter (the kit's background program) is not running for the project in {project}: in that folder, "
            f"run the kit's own start program, {shlex.quote(str(KIT_START))} (it is not this program's start). If you meant "
            f"another project, give --project DIR or change into that project's folder first")


class OvernightError(Exception):
    """A plain one-line reason for the person; printed as `error: <message>`."""


# ---- time ---------------------------------------------------------------------------------

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime:
    """An aware UTC time from `2026-12-05T18:04:09Z` (also with milliseconds or a +00:00 offset)."""
    value = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def new_run_id(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc)
    return now.strftime("%Y%m%d-%H%M%S")


# ---- the kit ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Kit:
    project: Path
    home: Path
    copy: Path
    mode: str
    person: str
    python: str
    src: str
    relate: str | None


def find_kit(project: Path | None = None, home: Path | None = None) -> Kit:
    """The project's kit: the project is the main working folder of the git repo holding `project`
    (default the current folder), as `start` finds it. Creates nothing."""
    main = project_of(Path(project) if project else Path.cwd())
    values = hooks.read_kit(main)
    if not values:
        raise OvernightError(no_kit_line(main))
    copy = Path(values.get("RELATE_COPY", ""))
    if not values.get("RELATE_COPY"):
        raise OvernightError(no_kit_line(main))
    if home is None:
        # `start` lays the copy out as <home>/copy with start.json beside it; so the copy's parent is the
        # home whether or not start.json is there yet
        home = copy.parent
    return Kit(project=main, home=Path(home), copy=copy, mode=values.get("RELATE_MODE", ""),
               person=values.get("RELATE_PERSON", ""), python=values.get("RELATE_PY", ""),
               src=values.get("RELATE_SRC", ""), relate=values.get("RELATE_PROGRAM") or None)


# ---- paths --------------------------------------------------------------------------------

@dataclass(frozen=True)
class HelperPaths:
    root: Path

    record = property(lambda s: s.root / "record.json")
    stream = property(lambda s: s.root / "stream.txt")
    stderr = property(lambda s: s.root / "stderr.txt")
    exit = property(lambda s: s.root / "exit.json")
    prompt = property(lambda s: s.root / "prompt.md")


SHALLOW_AT_START = "shallow-at-start"


@dataclass(frozen=True)
class RunPaths:
    root: Path

    run_json = property(lambda s: s.root / "run.json")
    heartbeat = property(lambda s: s.root / "heartbeat.jsonl")
    log = property(lambda s: s.root / "log.txt")
    merges = property(lambda s: s.root / "merges.jsonl")
    usage = property(lambda s: s.root / "usage.jsonl")
    cards = property(lambda s: s.root / "cards")
    helpers = property(lambda s: s.root / "helpers")
    worktrees = property(lambda s: s.root / "worktrees")
    summary_txt = property(lambda s: s.root / "summary.txt")
    summary_json = property(lambda s: s.root / "summary.json")
    demo_start = property(lambda s: s.root / "demo-start.json")
    demo_end = property(lambda s: s.root / "demo-end.json")
    stop_request = property(lambda s: s.root / "stop-request.json")
    # written (with the reason) once, without taking `lock`, when the run first notices a stop: from then on no helper is added
    # (a Start already building its helper holds `lock`; `finish` waits for it before it writes `stopped_at`)
    stopping = property(lambda s: s.root / "stopping")
    lock = property(lambda s: s.root / "run.lock")
    # the project's own shallow file as it was when the run started (empty when it had none): the safety
    # checks read history with this copy, so a helper's later change to `.git/shallow` is ignored
    shallow_at_start = property(lambda s: s.root / SHALLOW_AT_START)

    def helper(self, n: int) -> HelperPaths:
        return HelperPaths(self.helpers / f"{int(n):02d}")


def run_root(home: Path, run_id: str) -> Path:
    return Path(home) / "overnight" / run_id


def list_runs(home: Path) -> list[Path]:
    """The run folders (those holding run.json), oldest first."""
    base = Path(home) / "overnight"
    try:
        found = [p for p in base.iterdir() if p.is_dir() and (p / "run.json").is_file()]
    except OSError:
        return []
    return sorted(found, key=lambda p: p.name)


def latest_run(home: Path) -> Path | None:
    runs = list_runs(home)
    return runs[-1] if runs else None


def open_run(home: Path, run: str | None, project=None) -> RunPaths:
    """A run by id or by path; the latest when `run` is None."""
    if run is None:
        found = latest_run(home)
        if found is None:
            raise OvernightError(f"no {DISPLAY} run found; start one with {command('start --parts ... --until ... --cap ...', project, home)}")
        return RunPaths(found)
    as_path = Path(run)
    if as_path.is_absolute() or os.sep in run:
        if not (as_path / "run.json").is_file():
            raise OvernightError(f"{run} is not a {DISPLAY} run folder")
        return RunPaths(as_path)
    root = run_root(home, run)
    if not (root / "run.json").is_file():
        raise OvernightError(f"no {DISPLAY} run {run}")
    return RunPaths(root)


# ---- files --------------------------------------------------------------------------------

def write_json(path: Path, data) -> None:
    """Atomic: a temp file in the same folder, then a rename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict | None:
    """The file's object, None when the file is missing or cannot be read."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def append_jsonl(path: Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(obj, sort_keys=True) + "\n")
        handle.flush()


def read_jsonl(path: Path) -> list[dict]:
    """The file's objects; a torn last line (a write cut off) is skipped."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def log(run: RunPaths, line: str) -> None:
    run.root.mkdir(parents=True, exist_ok=True)
    with open(run.log, "a", encoding="utf-8") as handle:
        handle.write(f"{utc_now()} {line}\n")
        handle.flush()


@dataclass
class HelperContext:
    kit: Kit
    run: RunPaths
    n: int
    part: dict           # id, title, note
    version: dict        # id, sentence, signer
    worktree: Path
    branch: str
    settings: dict       # the `settings` object of run.json
    environ: dict        # the environment to start from
    signin: dict | None = None   # the laptop's sign-in this helper runs under (an entry of signins.json), else None
