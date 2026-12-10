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
from pathlib import Path

from . import crew, hooks, research
from .appwrites import WriteError
from .client import GatekeeperDown, NoAnswer
from .schema import ITEM_ID

CLAUDE_ENV = "RELATE_CREW_CLAUDE"   # the command that runs `claude`, for tests (the stand-in); default `claude`
CLAUDE_TTL = 60.0                   # seconds a look at `claude` is kept (it runs two programs)
MINUTES = (0.05, 720.0)
CAP_USD = (0.01, 1000.0)
ROUNDS = (1, 20)
MODEL = re.compile(r"(sonnet|opus|haiku|claude-[a-z0-9][a-z0-9.\-]{0,60})")
BODY_FIELDS = {"minutes", "cap_usd", "rounds", "model"}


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
    return {"can_start": why is None, "why_not": why, "defaults": defaults(),
            "jobs": [j for j in crew.JOBS if j not in dropped], "dropped": dropped, "last_error": last_error(root)}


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
            for j in r["jobs"] or [{"name": n, "checklist": []} for n in by_name]:
                live = by_name.get(j["name"])
                if not isinstance(live, dict):
                    jobs.append(j)
                    continue
                status = live.get("status")
                if status == "done" and r["running"] and (live.get("round") or 0) < (state.get("round") or 0):
                    status = "sat out"
                checklist = [{"item": c["item"], "done": bool(c.get("done"))} for c in live.get("checklist", []) if isinstance(c, dict)]
                jobs.append({"name": j["name"], "status": status if status in ("running", "done", "sat out", "stopped", "failed") else None,
                             "checklist": checklist or j["checklist"]})
            r["jobs"] = jobs
        out.append(r)
    return out


def _number(body: dict, name: str, low: float, high: float, whole: bool = False):
    value = body[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (whole and not isinstance(value, int) and value != int(value)):
        raise WriteError(400, f"{name} must be {'a whole number' if whole else 'a number'}")
    if not low <= value <= high:
        raise WriteError(422, f"{name} must be from {low:g} to {high:g}")
    return int(value) if whole else float(value)


def overrides(body: dict) -> list[str]:
    """The `crew` flags the body's overrides make, each validated; nothing for a field that is not sent."""
    unknown = sorted(set(body) - BODY_FIELDS)
    if unknown:
        raise WriteError(400, "the only fields are minutes, cap_usd, rounds and model; not " + ", ".join(unknown))
    argv: list[str] = []
    if "minutes" in body:
        argv += ["--minutes", f"{_number(body, 'minutes', *MINUTES):g}"]
    if "cap_usd" in body:
        argv += ["--cap-usd", f"{_number(body, 'cap_usd', *CAP_USD):g}"]
    if "rounds" in body:
        argv += ["--rounds", str(_number(body, "rounds", *ROUNDS, whole=True))]
    if "model" in body:
        model = body["model"]
        if not isinstance(model, str):
            raise WriteError(400, "model must be text")
        if model != crew.DEFAULT_MODEL and not MODEL.fullmatch(model):
            raise WriteError(422, f"model must be sonnet, opus, haiku or a full model name that starts with claude-, not {model[:40]!r}")
        argv += ["--model", model]
    return argv


class CrewWrites:
    def __init__(self, copy_dir, person: str | None, project=None):
        self.root = Path(copy_dir)
        self.person = person
        self.project = Path(project) if project is not None else None
        self._lock = threading.Lock()
        self._starting: subprocess.Popen | None = None

    def start(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/crew`: starts `python -m gatekeeper crew DIR` for this copy and answers 202 `{"run": null,
        "pid": n}` as soon as the runner's process is started (n is the runner's own process id); it never waits for
        the run to appear, and the screen reads `GET /api/research`. 409 when a run of this copy is running (or just
        started); 422 when the page server has no person. Every other refusal is the runner's own, written to its log
        and shown by `GET /api/research`'s `crew.why_not` before a person starts."""
        if self.person is None:
            raise WriteError(422, "this page server was started without --person, so the crew does not know whose "
                                  "Claude Code login to use; start the page server with --person NAME")
        flags = overrides(body)
        copy = self.root.resolve()
        with self._lock:
            starting = self._starting
            if starting is not None and starting.poll() is None and not any(st.get("pid") == starting.pid for _, st in crew.runs_of(copy)):
                raise WriteError(409, "a crew run of this copy is being started; wait a moment")
            found = crew.running_run(copy)
            if found is not None:
                raise WriteError(409, f"a crew run of this copy is already running ({found[0].name}); stop it or wait for it to end")
            argv = [sys.executable, "-m", "gatekeeper", "crew", str(self.root), "--person", self.person,
                    "--claude", claude_command(), *flags]
            if self.project is not None:
                argv += ["--project", str(self.project)]
            src = str(Path(__file__).resolve().parents[1])
            env = crew.child_env(PYTHONPATH=src + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
            logs = crew.runs_dir(copy)
            try:
                logs.mkdir(parents=True, exist_ok=True)
                log = logs / f"runner-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
                with open(log, "w", encoding="utf-8") as out:
                    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, env=env)
                log.with_name(log.name + ".pid").write_text(str(proc.pid), encoding="utf-8")
            except OSError as e:
                raise WriteError(500, f"the crew could not be started ({e})") from None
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

    def start_from_talk(self, person: str, question: str, turn_id: str, quote_id: str | None = None,
                        follows_up: str | None = None) -> tuple[int, dict]:
        """Start a research pass for a question asked in the Talk turn `turn_id` (the Talk research hand-off,
        docs/research-shelf.md). The new report is `ASKED_IN` that turn; when `follows_up` names an earlier report the
        new one `FOLLOWS_UP` it, and `quote_id` names the `Quote` the question came from. Answers as `start` does."""
        raise NotImplementedError("start_from_talk is built by the hand-off piece of the research shelf")

    def compare_writeup(self, person: str, report_ids: list[str], turn_id: str) -> tuple[int, dict]:
        """Write one report that `COMPARES` each of `report_ids` (two or more), asked in the Talk turn `turn_id`
        (docs/research-shelf.md); `ASKED_IN` that turn. Answers as `start` does."""
        raise NotImplementedError("compare_writeup is built by the hand-off piece of the research shelf")

    def quote(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/quote {"section", "start", "end", "text", "words", "turn"}`: records the page server's
        person's quote through `research.record_quote`. 501 until that is built."""
        try:
            research.record_quote(self.root, self.person, body.get("section"), body.get("start"), body.get("end"),
                                  body.get("text"), body.get("words", ""), body.get("turn"))
        except NotImplementedError as e:
            raise WriteError(501, str(e)) from None
        return 200, {"ok": True}

    def reading(self, body: dict) -> tuple[int, dict]:
        """`POST /api/research/reading {"report", "until", "section"?, "start"?, "end"?}`: records the page server's
        person's reading through `research.record_reading`. 501 until that is built."""
        try:
            research.record_reading(self.root, self.person, body.get("report"), body.get("until"),
                                    body.get("section"), body.get("start"), body.get("end"))
        except NotImplementedError as e:
            raise WriteError(501, str(e)) from None
        return 200, {"ok": True}
