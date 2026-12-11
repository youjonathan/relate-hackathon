"""The research crew on the page (docs/page-data.md `crew` and `runs`, docs/app-writes.md): what the page
reads about the crew, and the two routes that start a run and stop it.

Reading: `crew_state` says whether this copy can start a run (and, if not, why, in the plain words the
`crew` command itself uses), `runs_view` puts this laptop's own state file (`crew.py`'s reader) over each
run the graph holds. A run made on another copy and synced is shown from the graph alone (`here` false).

Writing: `CrewWrites.start` starts `python -m gatekeeper crew DIR` for this copy and answers at once, never
waiting for the run to appear or to end; `CrewWrites.stop` sends the stop rule's SIGTERM to this laptop's running run and never
stops anything by name. The page server holds no key and the crew writes through the running gatekeeper.
"""

import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import crew, crewchoice, hooks, research, researchstate
from .appwrites import WriteError
from .client import GatekeeperDown, NoAnswer
from .schema import ITEM_ID

CLAUDE_ENV = "RELATE_CREW_CLAUDE"   # the command that runs `claude`, for tests (the stand-in); default `claude`
CLAUDE_TTL = 60.0                   # seconds a look at `claude` is kept (it runs two programs)
MINUTES = (0.05, 720.0)             # the limits `crewchoice` holds the orchestrator's choice to
CAP_USD = (0.01, 1000.0)
ROUNDS = (1, 20)
MODEL = re.compile(r"(sonnet|opus|haiku|claude-[a-z0-9][a-z0-9.\-]{0,60})")
READING_GAP = 2.0                  # seconds: at most one reading per person per report in this time
QUESTION_MAX = 1000


def claude_command() -> str:
    return os.environ.get(CLAUDE_ENV) or "claude"


class _ClaudeLook:
    """`crew.check_claude`'s answer, kept for CLAUDE_TTL seconds and refreshed in the background, so a page that
    asks every second does not run `claude` every second. The first look is made where it is asked."""

    def __init__(self):
        self._lock = threading.Lock()
        self._at = None
        self._why = None
        self._busy = False

    def _look(self, command: str) -> None:
        try:
            crew.check_claude(command)
            why = None
        except crew.CrewError as e:
            why = str(e)
        with self._lock:
            self._why, self._at, self._busy = why, time.monotonic(), False

    def why_not(self, command: str) -> str | None:
        with self._lock:
            first = self._at is None
            stale = not first and time.monotonic() - self._at > CLAUDE_TTL and not self._busy
            if stale:
                self._busy = True
        if first:
            self._look(command)
        elif stale:
            threading.Thread(target=self._look, args=(command,), daemon=True).start()
        with self._lock:
            return self._why


_CLAUDE = _ClaudeLook()


def defaults() -> dict:
    return {"minutes": crew.DEFAULT_MINUTES, "cap_usd": crew.DEFAULT_CAP_USD, "rounds": crew.DEFAULT_ROUNDS,
            "saturation": crew.SATURATION_ROUNDS, "model": crew.DEFAULT_MODEL}


def _reason(root: Path, kinds, reader, person: str | None, running: bool) -> tuple[str | None, list[str]]:
    """`(why not, jobs dropped)`: the first of `crew.preflight`'s refusals that holds for this copy, in its
    order and its words, else None; and the jobs that would not run because no event is signed."""
    from .client import call
    from .copy import Copy, CopyError, load_slipbook
    if person is None:
        return ("this page server was started without --person, so the crew does not know whose Claude Code login "
                "to use; start the page server with --person NAME", [])
    try:
        answer = call(root, {"op": "ping"}, timeout=2.0)
    except (GatekeeperDown, NoAnswer):
        answer = None
    if not answer or not answer.get("ok"):
        return ("All-Nighter is not running for this copy, so no research run was started; start it first "
                "(`./start`).", [])
    if not crew.kinds_allow_crew(kinds):
        return "this copy's kinds have no research runs, so the crew cannot run; take the newer kinds file", []
    try:
        helper = (crew.read_state(root / "state.json") or {}).get("helper")
        book, _ = load_slipbook(Copy.open(root))
    except (CopyError, OSError, ValueError) as e:
        return f"this copy cannot be read as a full copy ({e}), so the crew cannot run", []
    if not crew.slip_allows_crew(book.current(helper) if helper else None, kinds):
        return ("the laptop's helper slip lacks the crew's lines, so it may not write a run or a report; "
                "run `./start` to take the newer helper slip"), []
    try:
        ctx = crew.read_context(reader)
    except crew.CrewError as e:
        why = str(e)
        if "more than one idea" in why:
            why = why.split(": give idea=ID")[0] + "; the app starts a run only when there is one idea, so use `crew DIR --idea ID`"
        return why, []
    if not reader(crew._PERSON, {"p": hooks.named_id(root, "Person", person)}):
        return f"{person} has confirmed nothing on this team yet, so a run cannot be for that person", []
    if running:
        return "a crew run of this copy is already running; stop it or wait for it to end", []
    event = ctx["event"]
    dropped = [] if event and event["lines"] else list(crew.NEEDS_EVENT)
    if os.environ.get(CLAUDE_ENV) and "crew_standin" in claude_command():
        return None, dropped
    return _CLAUDE.why_not(claude_command()), dropped


def crew_state(root: Path, kinds, reader, person: str | None, runs: list[dict]) -> dict:
    """`GET /api/research`'s `crew`: whether a run can start here, the defaults and the jobs that would run
    (`dropped` names the jobs left out because no event is signed)."""
    why, dropped = _reason(root, kinds, reader, person, any(r["running"] for r in runs))
    state = {"can_start": why is None, "why_not": why, "defaults": defaults(),
             "jobs": [j for j in crew.JOBS if j not in dropped], "dropped": dropped, "last_error": last_error(root)}
    if crewchoice.is_on(root):   # with `orchestrator_decides` on, the orchestrator's own choice and its one line
        from . import demostate
        found = demostate.event_deadline(reader)
        state["choice"] = crewchoice.choose(root, datetime.now(timezone.utc), deadline=crewchoice._parse((found or {}).get("deadline")))
    return state


def last_error(root: Path) -> str | None:
    """Why this laptop's newest start made no run: the last line of its runner log (the refusal, without its
    `error: ` lead), when the log never reached `crew run <id>:` and the runner is gone (a start made by the page server
    leaves `<log>.pid`; a log with no such file is a start from the command line, whose runner printed its end). None
    when the newest start made a run, is still starting, or there is no start."""
    logs = sorted(crew.runs_dir(root.resolve()).glob("runner-*.log"), key=lambda p: p.stat().st_mtime)
    if not logs:
        return None
    log = logs[-1]
    try:
        lines = [x.strip() for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    except OSError:
        return None
    try:
        pid = int(log.with_name(log.name + ".pid").read_text().strip())
    except (OSError, ValueError):
        pid = None
    if any(x.startswith("crew run ") for x in lines):
        return None
    if pid is not None and "gatekeeper crew" in (crew.command_of(pid) or ""):
        return None   # the runner is still starting
    if not lines:
        return "The crew's runner stopped before it started a run." if pid is not None else None
    return lines[-1].removeprefix("error: ")


def runs_view(root: Path, runs: list[dict]) -> list[dict]:
    """The stored runs (`researchstate.read_runs`) with this laptop's own state file over each one that was
    started here: `here`, `running`, `cost_usd`, `round` and each job's status and ticks."""
    copy = root.resolve()
    out = []
    for r in runs:
        state = crew.read_state(crew.runs_dir(copy) / r["id"] / "state.json") if ITEM_ID.fullmatch(r["id"] or "") else None
        r = {**r, "running": False, "here": state is not None, "cost_usd": None, "round": None}
        if state is not None:
            r["cost_usd"], r["round"] = state.get("cost_usd"), state.get("round")
            r["running"] = r["report"] is None and crew.is_runner(state, copy)
            by_name = state.get("jobs") if isinstance(state.get("jobs"), dict) else {}
            jobs = []
            for j in r["jobs"] or [{"name": n, "topic": researchstate.job_topic(n), "checklist": []} for n in by_name]:
                live = by_name.get(j["name"])
                if not isinstance(live, dict):
                    jobs.append(j)
                    continue
                status = live.get("status")
                if status == "done" and r["running"] and (live.get("round") or 0) < (state.get("round") or 0):
                    status = "sat out"
                checklist = [{"item": c["item"], "done": bool(c.get("done"))} for c in live.get("checklist", []) if isinstance(c, dict)]
                jobs.append({"name": j["name"], "topic": j.get("topic") or researchstate.job_topic(j["name"]), "status": status if status in ("running", "done", "sat out", "stopped", "failed") else None,
                             "checklist": checklist or j["checklist"]})
            r["jobs"] = jobs
        out.append(r)
    return out


class CrewWrites:
    def __init__(self, copy_dir, person: str | None, project=None):
        self.root = Path(copy_dir)
        self.person = person
        self.project = Path(project) if project is not None else None
        self._lock = threading.Lock()
        self._starting: subprocess.Popen | None = None
        self._read_at: dict[tuple[str, str], float] = {}   # (person, report) -> when its last reading was taken
        self._read_lock = threading.Lock()

    def start(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/crew`: starts `python -m gatekeeper crew DIR` for this copy, with the run's defaults (a run
        has no settings; the body is `{}`), and answers 202 `{"run": null, "pid": n}` as soon as the runner's process is
        started (n is the runner's own process id); it never waits for the run to appear, and the screen reads
        `GET /api/research`. 409 when a run of this copy is running (or just started); 422 when the page server has no
        person. Every other refusal is the runner's own, written to its log and shown by `GET /api/research`'s
        `crew.why_not` before a person starts. With the `orchestrator_decides` switch on, the run starts with
        `crewchoice.choose`'s minutes, cap, rounds and model instead of the defaults."""
        if self.person is None:
            raise WriteError(422, "this page server was started without --person, so the crew does not know whose "
                                  "Claude Code login to use; start the page server with --person NAME")
        if body:
            raise WriteError(400, "a research run has no settings; send an empty body, not " + ", ".join(sorted(body)))
        flags: list[str] = []
        if crewchoice.is_on(self.root):   # the orchestrator's own choice, held to the limits `choose` keeps
            picked = crewchoice.choose(self.root, datetime.now(timezone.utc))
            flags = ["--minutes", f"{picked['minutes']:g}", "--cap-usd", f"{picked['dollars']:g}",
                     "--rounds", str(int(picked["rounds"])), "--model", str(picked["model"])]
        return self._spawn(self.person, flags, guard=True)

    def _spawn(self, person: str, flags: list[str], guard: bool) -> tuple[int, dict]:
        """Start the runner for `person` with `flags`; with `guard` only one run of this copy is started or running."""
        copy = self.root.resolve()
        with self._lock:
            starting = self._starting
            if guard:
                if starting is not None and starting.poll() is None and not any(st.get("pid") == starting.pid for _, st in crew.runs_of(copy)):
                    raise WriteError(409, "a crew run of this copy is being started; wait a moment")
                found = crew.running_run(copy)
                if found is not None:
                    raise WriteError(409, f"a crew run of this copy is already running ({found[0].name}); stop it or wait for it to end")
            argv = [sys.executable, "-m", "gatekeeper", "crew", str(self.root), "--person", person,
                    "--claude", claude_command(), *flags]
            if self.project is not None:
                argv += ["--project", str(self.project)]
            src = str(Path(__file__).resolve().parents[1])
            env = crew.child_env(PYTHONPATH=src + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
            logs = crew.runs_dir(copy)
            try:
                logs.mkdir(parents=True, exist_ok=True)
                log = logs / f"runner-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{time.monotonic_ns() % 10**6}.log"
                with open(log, "w", encoding="utf-8") as out:
                    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, env=env)
                log.with_name(log.name + ".pid").write_text(str(proc.pid), encoding="utf-8")
            except OSError as e:
                raise WriteError(500, f"the crew could not be started ({e})") from None
            if guard:
                self._starting = proc
            threading.Thread(target=proc.wait, daemon=True).start()  # reaped when it ends
        return 202, {"run": None, "pid": proc.pid}

    def stop(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/crew/stop`: this laptop's running run is asked to stop by `crew.request_stop` (the
        stop rule: the state file's process id, and `ps` showing that runner with this copy); else
        `{"stopped": false}`."""
        found = crew.request_stop(self.root.resolve())
        return 200, {"stopped": found is not None}

    def share(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/share {"note": id}`: records a note kept only on this laptop (a note that names people,
        `docs/research.md`) and its links through the running gatekeeper, NOTED by the page server's person, then removes
        the local file. 409 when no such note is kept here (shared already, or never made here); 422 for every other
        refusal, in the note command's own words; 422 when the page server has no person."""
        if self.person is None:
            raise WriteError(422, "this page server was started without --person, so a note cannot be shared in anyone's "
                                  "name; start the page server with --person NAME")
        unknown = sorted(set(body) - {"note"})
        if unknown or not isinstance(body.get("note"), str):
            raise WriteError(400, 'the body is {"note": the id of a note kept on this laptop}')
        try:
            lines = research.share_local(self.root, body["note"], self.person)
        except research.ResearchError as e:
            raise WriteError(409 if "is not kept on this laptop" in str(e) else 422, str(e)) from None
        except hooks.HooksError as e:
            raise WriteError(422, str(e)) from None
        return 200, {"ok": True, "note": body["note"], "lines": lines}

    @staticmethod
    def _ids(**named) -> None:
        for what, value in named.items():
            if not isinstance(value, str) or not ITEM_ID.fullmatch(value):
                raise WriteError(400, f"{what} is not an id")

    def start_from_talk(self, person: str, question: str, turn_id: str, quote_id: str | None = None,
                        follows_up: str | None = None) -> dict:
        """Start a research pass for a question asked in the Talk turn `turn_id` (the Talk research hand-off,
        docs/research-shelf.md), with the run's defaults and no settings. The run is `ASKED_IN` that turn and so is its
        report; when `follows_up` names an earlier report the new one `FOLLOWS_UP` it, and `quote_id` names the `Quote`
        the question came from (its passage goes into what the crew is told). Answers `{"started": bool, "why": text or
        None, "pid": runner process id or None}`: it checks every precondition it can before it starts (the question and
        ids, the person, the kinds and the helper slip, the turn, the report and the quote in the graph, a run already
        going or being started, the claude command) and `started` is false with `why` in one plain line when one fails;
        it never raises for a refusal. A runner that still refuses leaves its words as `last_error`."""
        try:
            if not isinstance(person, str) or not person.strip():
                raise WriteError(422, "there is no person to run the research for")
            if not isinstance(question, str) or not question.strip() or len(question.strip()) > QUESTION_MAX:
                raise WriteError(400, f"the question must be text of 1 to {QUESTION_MAX} characters")
            self._ids(turn_id=turn_id)
            for what, value in (("quote_id", quote_id), ("follows_up", follows_up)):
                if value is not None:
                    self._ids(**{what: value})
            self._precheck(person.strip(), question.strip(), turn_id, quote_id, follows_up)
            flags = [f"--question={question.strip()}", "--asked-in", turn_id]
            if quote_id:
                flags += ["--quote-id", quote_id]
            if follows_up:
                flags += ["--follows-up", follows_up]
            status, body = self._spawn(person.strip(), flags, guard=True)
        except WriteError as e:
            return {"started": False, "why": str(e), "pid": None}
        return {"started": True, "why": None, "pid": body.get("pid")}

    def _precheck(self, person: str, question: str, turn_id: str, quote_id, follows_up) -> None:
        """The refusals the runner would make, found before it starts: raises WriteError with the runner's own words."""
        command = claude_command()
        standin = "crew_standin" in command
        opts = {"asked_in": turn_id, "question": question, "follows_up": follows_up, "quote_id": quote_id, "idea": None,
                "person": person, "jobs": None, "claude": command, "standin": True}   # the claude command is looked at below, cached
        try:
            crew.preflight(self.root, opts)
        except crew.CrewError as e:
            raise WriteError(422, str(e)) from None
        except (hooks.HooksError, OSError, ValueError) as e:
            raise WriteError(422, f"the run could not be checked ({e})") from None
        if not standin:
            why = _CLAUDE.why_not(command)
            if why:
                raise WriteError(422, why)

    def compare_writeup(self, person: str, report_ids: list[str], turn_id: str) -> tuple[int, dict]:
        """Write one report that `COMPARES` each of `report_ids` (two or more), asked in the Talk turn `turn_id`
        (docs/research-shelf.md); `ASKED_IN` that turn. No research job runs: the runner makes only the editor's call,
        over the reports' own prose. Answers as `start` does (202), and 400 for ids that are not usable; it does not
        wait for, or block on, a crew run."""
        if not isinstance(person, str) or not person.strip():
            raise WriteError(422, "there is no person to write this for")
        if (not isinstance(report_ids, (list, tuple)) or len(report_ids) < 2 or len(report_ids) > 8
                or len(set(report_ids)) != len(report_ids)):
            raise WriteError(400, "name two to eight different reports to compare")
        self._ids(turn_id=turn_id)
        for report in report_ids:
            self._ids(report=report)
        return self._spawn(person.strip(), ["--compare", ",".join(report_ids), "--asked-in", turn_id], guard=False)

    @staticmethod
    def _bad(e: research.ResearchError) -> WriteError:
        return WriteError(400 if isinstance(e, research.BadInput) else 422, str(e))

    def reading(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/reading {"report", "until"}`: records the page server's person's reading through
        `research.record_reading`; answers `{"ok": true, "reading": id}`. At most one reading per person per report in
        `READING_GAP` seconds (429 after that, nothing recorded); `until` at most about a minute ahead. 400 for input that
        is not usable, 422 when the page server has no person or the record cannot be made."""
        if self.person is None:
            raise WriteError(422, "this page server was started without --person, so a reading cannot be recorded in anyone's name; "
                                  "start the page server with --person NAME")
        unknown = sorted(set(body) - {"report", "until"})
        if unknown:
            raise WriteError(400, "the body is {report, until}; not " + ", ".join(unknown))
        key = (self.person, body.get("report") if isinstance(body.get("report"), str) else "")
        with self._read_lock:   # held across the write: two near-simultaneous posts make one reading
            last = self._read_at.get(key)
            if last is not None and time.monotonic() - last < READING_GAP:
                raise WriteError(429, f"a reading of this report was recorded a moment ago; one every {READING_GAP:g} seconds at most")
            try:
                reading_id = research.record_reading(self.root, self.person, body.get("report"), body.get("until"))
            except research.ResearchError as e:
                raise self._bad(e) from None
            except hooks.HooksError as e:
                raise WriteError(422, str(e)) from None
            self._read_at[key] = time.monotonic()
            if len(self._read_at) > 500:
                cutoff = time.monotonic() - READING_GAP
                self._read_at = {k: v for k, v in self._read_at.items() if v >= cutoff}
        return 200, {"ok": True, "reading": reading_id}
