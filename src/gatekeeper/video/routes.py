"""The demo video on the page (docs/app-writes.md, docs/page-data.md, docs/video.md "From the app"): `GET /api/video`, the
files under `GET /api/video/file/<id>/<name>`, and the POST routes that start a step of a make or a check (detached, as the
crew starts a run) or change the team's own files. Only with the switch `video` on: `pageserver.py` hands over the paths
`/api/video...` only then, and with it off they answer exactly as an address the server does not know.

The page server holds no key and never runs `claude` here itself, except the one reviewer call on a new note (a thread that
uses the crew's own `Call`). A step runs as `python -m gatekeeper video <sub> DIR ...`, the same command a person types.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .. import crew, pictures, pins, switches
from ..appwrites import WriteError
from ..crewwrites import _ClaudeLook
from . import check, codechecks, helpers, make, media, rules as rules_mod, templates

SWITCH = "video"
CLAUDE_ENV = "RELATE_VIDEO_CLAUDE"      # the command that runs `claude`, for tests (the stand-in); default `claude`
MINUTES = (0.05, 720.0)
CAP_USD = (0.01, 1000.0)
STEPS = ("script", "moments", "film", "picks", "render")
FILE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
              ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".wav": "audio/wav", ".mp3": "audio/mpeg",
              ".m4a": "audio/mp4"}   # a fixed table; `picks.html` of a make is the one page served as HTML, and any other name is a download
DOWNLOADS = {".html": None, ".bin": None}   # named files that are only ever sent as a download (the picks page excepted)
FILE_FOLDERS = ("", "frames", "sheets", "picks")   # where a name is looked for in a check's or a make's folder
ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_.\-]{0,60}")
CUT = re.compile(r"cut-[0-9]+\.mp4")
NOTE_ID = re.compile(r"N[0-9]+")
CHUNK = 1 << 20
PICKS_POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src data:; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")   # the picks page holds its own script
PYTHON_TTL = 60.0
FRAMES_FILE = "frames.json"     # in the team's video home: which picture is which frame (picture id, folder, cut, name, time, hash)
FRAME_FIELDS = {"folder", "cut", "name", "seconds"}
STILL_EXTS = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png"}


def claude_command() -> str:
    return os.environ.get(CLAUDE_ENV) or "claude"


def evidence_of(rule: dict | None) -> str:
    """What backs a rule, in words: a team rule's first quote, else how many pieces of feedback the starter rule came from.
    A starter rule carries no quote."""
    if not rule:
        return ""
    quotes = rule.get("quotes") or []
    if quotes:
        return f'"{quotes[0]["text"][:200]}"'
    # stand-in words (picks page)
    return f"from {rule['pieces']} pieces of feedback" if rule.get("pieces") else ""


def _refuse(e: Exception) -> WriteError:
    return WriteError(422, str(e))


def _fields(body: dict, allowed: set, what: str) -> None:
    unknown = sorted(set(body) - allowed)
    if unknown:
        # stand-in words (picks page)
        raise WriteError(422, f"{what} takes only these fields: " + ", ".join(sorted(allowed)) + f"; not {unknown[0]}")


def _text(body: dict, name: str, limit: int, required: bool = True) -> str:
    value = body.get(name)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        # stand-in words (picks page)
        raise WriteError(422, f"{name} must be text")
    if len(value) > limit or any(ord(c) < 32 and c != "\n" for c in value):
        # stand-in words (picks page)
        raise WriteError(422, f"{name} must be at most {limit} characters, with no control characters")
    return value.strip()


def _number(body: dict, name: str, bounds: tuple) -> float | None:
    if name not in body:
        return None
    value = body[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        # stand-in words (picks page)
        raise WriteError(422, f"{name} must be a number")
    if not bounds[0] <= value <= bounds[1]:
        # stand-in words (picks page)
        raise WriteError(422, f"{name} must be from {bounds[0]:g} to {bounds[1]:g}")
    return float(value)


def _flag(body: dict, name: str) -> bool:
    value = body.get(name, False)
    if not isinstance(value, bool):
        # stand-in words (picks page)
        raise WriteError(422, f"{name} must be true or false")
    return value


class VideoRoutes:
    def __init__(self, copy_dir, person: str | None, project=None, writes=None, data=None):
        self.root = Path(copy_dir)
        self.person = person
        self.project = Path(project) if project is not None else None
        self.writes = writes            # `AppWrites`: a note's part draft is saved as a Notes suggestion file
        self.data = data                # `PageData`
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._what = ""
        self._last: dict | None = None
        self._claude = _ClaudeLook()
        self._python: tuple[float, str | None] | None = None

    # ---- what the files say -------------------------------------------------------------------

    def _checkout(self) -> Path | None:
        if self.project is None:
            return None
        from ..demotests import checkout_of
        return checkout_of(self.project)

    def _need_checkout(self) -> Path:
        checkout = self._checkout()
        if checkout is None:
            # stand-in words (picks page)
            raise WriteError(422, "this page server was started without --project, so the team's video files have no folder; "
                                  "start the page server with --project FOLDER")
        return checkout

    def _home(self) -> Path:
        return check.home(self.root)

    def running(self) -> dict | None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return {"what": self._what, "pid": self._proc.pid}
        return None

    def why_not(self, claude: bool = True) -> str | None:
        """Why a step cannot start here, in one line, or None: no project folder, no `ffmpeg` or `ffprobe`, no `claude`."""
        if self.project is None:
            # stand-in words (picks page)
            return ("this page server was started without --project, so the team's video files have no folder; "
                    "start the page server with --project FOLDER")
        for program in ("ffmpeg", "ffprobe"):
            if shutil.which(program) is None:
                # stand-in words (picks page)
                return f"{program} is not installed here, so no video can be made or checked; install ffmpeg"
        if claude:
            return self._claude.why_not(claude_command())
        return None

    def why_not_pages(self) -> str | None:
        """Why the drawing and filming steps cannot run here: no Python that has Playwright (`templates.find_python`)."""
        now = time.monotonic()
        if self._python is None or now - self._python[0] > PYTHON_TTL:
            try:
                templates.find_python()
                why = None
            except media.MediaError as e:
                why = str(e)
            self._python = (now, why)
        return self._python[1]

    def _rules(self, checkout) -> list[dict]:
        data = rules_mod.load_or_starter(checkout) if checkout is not None else rules_mod.starter()
        return [{"id": r["id"], "words": r["words"], "why": r["why"], "check": r["check"], "on": r["on"], "scope": r["scope"],
                 "source": r["source"], "evidence": evidence_of(r), "pieces": r.get("pieces", 0)} for r in data["rules"]]

    def _report(self, checkout) -> dict | None:
        report = check.latest(self.root)
        if report is None:
            return None
        by_id = {r["id"]: r for r in (rules_mod.load_or_starter(checkout) if checkout is not None else rules_mod.starter())["rules"]}
        notes = [{**n, "id": f"{report['id']}:{i}", "words": by_id.get(n["rule"], {}).get("words", ""),
                  "evidence": evidence_of(by_id.get(n["rule"]))} for i, n in enumerate(report["notes"])]
        return {"id": report["id"], "at": report["at"], "input": report["input"], "limit_seconds": report.get("limit_seconds"),
                "notes": notes, "frames": sorted({n["frame"] for n in report["notes"]}),
                "for_a_person": [{"id": rid, "words": by_id.get(rid, {}).get("words", "")} for rid in report["for_a_person"]],
                "skipped": report.get("skipped", {}), "helpers": report["helpers"], "dropped": report.get("dropped", 0)}

    @staticmethod
    def _film(checkout) -> list[dict]:
        if checkout is None:
            return []
        try:
            return [{"id": e["id"], "moment": e["moment"], "address": e["address"], "seconds": e["seconds"]} for e in make.load_film(checkout)]
        except make.MakeError:
            return []

    def _make_view(self, checkout) -> dict | None:
        mk = make.newest(self.root)
        if mk is None:
            return None
        busy = self.running() is not None
        try:
            state = make.load_state(mk) if busy or checkout is None else make.refresh(mk, checkout)
        except make.MakeError as e:
            return {"id": mk.name, "error": str(e)}
        picks = (mk / "picks.html").is_file()
        return {"id": mk.name, "at": state.get("at"), "steps": {name: state["steps"].get(name, {"state": "not started", "reason": ""})
                                                                 for name in make.STEPS},
                "cuts": [{"name": c, "url": f"/api/video/file/{mk.name}/{c}"} for c in state.get("cuts", []) if (mk / c).is_file()],
                "picks_page": f"/api/video/file/{mk.name}/picks.html" if picks else None, "voice": state.get("voice") is not None}

    def view(self) -> dict:
        """`GET /api/video`."""
        checkout = self._checkout()
        out: dict = {"switch": True, "project": checkout is not None}
        why = self.why_not()
        out.update(can_make=why is None, why_not=why, why_not_pages=self.why_not_pages(), running=self.running(), last=self._last)
        out["make"] = self._make_view(checkout)
        script = make.load_script(checkout) if checkout is not None else None
        words = {x["id"]: x["words"] for x in (script or {"lines": []})["lines"]}
        out["script"] = None if script is None else {
            "lines": script["lines"], "approved": make.is_approved(script), "approved_by": script["approved_by"],
            "approved_at": script["approved_at"], "sha256": script["sha256"]}
        moments = make.load_moments(checkout) if checkout is not None else None
        out["moments"] = [{**m, "words": words.get(m["line"], ""), "open": len(m["options"]) > 1 and not m["pick"]}
                          for m in (moments or {"moments": []})["moments"]]
        out["film"] = self._film(checkout)
        out["check"] = self._report(checkout)
        out["rules"] = self._rules(checkout)
        notes = helpers.load_notes(checkout)["notes"] if checkout is not None else []
        inputs = {r["id"]: r["input"] for r in check.reports(self.root)}   # a note belongs to the check it was written against
        if self._pins_on():
            out["frames"] = self._frames()
        out["notes"] = [{"id": n["id"], "at": n["at"], "words": n["words"], "by": n.get("by", ""), "when": n.get("when", ""),
                         "check": n.get("check"), "kept": n.get("kept"), "rule": n.get("rule"), "proposed": n.get("proposed"),
                         "of": ({"make": inputs[n["check"]]["make"], "cut": inputs[n["check"]]["cut"]}
                                if "make" in inputs.get(n.get("check"), {}) else None)}
                        for n in notes]
        return out

    # ---- the files --------------------------------------------------------------------------------

    def _folder_of(self, folder_id: str) -> Path | None:
        if not ID.fullmatch(folder_id):
            return None
        for base in (check.checks_dir(self.root), make.makes_dir(self.root)):
            folder = base / folder_id
            if folder.is_dir():
                return folder
        return None

    @staticmethod
    def _found(folder: Path, name: str) -> Path | None:
        """The file called `name` in the folder's own listing (or in `frames`, `sheets` or `picks` there): never a path built
        from the request, so `..` and a name in another folder find nothing."""
        if not name or "/" in name or "\\" in name or Path(name).suffix.lower() not in FILE_TYPES | DOWNLOADS:
            return None
        for sub in FILE_FOLDERS:
            where = folder / sub if sub else folder
            try:
                for p in where.iterdir():
                    if p.name == name and p.is_file() and not p.is_symlink():
                        return p
            except OSError:
                continue
        return None

    def _send_file(self, h, folder_id: str, name: str) -> None:
        folder = self._folder_of(folder_id)
        path = self._found(folder, name) if folder else None
        if path is None:
            # stand-in words (picks page)
            h._json(404, {"ok": False, "reason": "not found"})
            return
        picks = path.name == "picks.html" and path.parent == folder and folder.parent == make.makes_dir(self.root)
        kind = "text/html" if picks else FILE_TYPES.get(path.suffix.lower(), "application/octet-stream")
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        header = h.headers.get("Range")
        if header and kind.startswith("video/"):
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
            if not m or (m.group(1) == "" and m.group(2) in ("", "0")) or size == 0:
                code = 416
            elif m.group(1) == "":
                start = max(size - int(m.group(2)), 0)
                code = 206
            else:
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                code = 206 if start <= end and start < size else 416
        if code == 416:
            # stand-in words (picks page)
            h._json(416, {"ok": False, "reason": "the range is not in the file"}, extra={"Content-Range": f"bytes */{size}"})
            return
        from ..pageserver import log
        log(f"{h.command} {h.path} -> {code}")
        h.send_response(code)
        h.send_header("Content-Type", kind + ("; charset=utf-8" if kind == "text/html" else ""))
        h.send_header("Content-Length", str(end - start + 1))
        h.send_header("Cache-Control", "no-store")
        h.send_header("Accept-Ranges", "bytes")
        if code == 206:
            h.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if picks:
            h.send_header("Content-Security-Policy", PICKS_POLICY)
        else:
            h.send_header("X-Content-Type-Options", "nosniff")
        if kind == "application/octet-stream":
            h.send_header("Content-Disposition", "attachment")
        h.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(CHUNK, left))
                if not chunk:
                    break
                h.wfile.write(chunk)
                left -= len(chunk)

    def read(self, h, path: str) -> None:
        """`GET /api/video` and `GET /api/video/file/<id>/<name>`, answered through the handler `h`."""
        try:
            parts = path.rstrip("/").split("/")
            if parts == ["", "api", "video"]:
                h._json(200, self.view())
            elif len(parts) == 6 and parts[3] == "file" and parts[5] == "pinned" and self._pins_on():
                h._json(200, self._pinned(unquote(parts[4])))
            elif len(parts) == 6 and parts[3] == "file":
                self._send_file(h, unquote(parts[4]), unquote(parts[5]))
            else:
                # stand-in words (picks page)
                h._json(404, {"ok": False, "reason": "not found"})
        except WriteError as e:
            h._json(e.status, {"ok": False, "reason": e.reason})
        except (make.MakeError, rules_mod.RulesError, helpers.HelperError, check.CheckError) as e:
            h._json(422, {"ok": False, "reason": str(e)})

    # ---- the routes that write ----------------------------------------------------------------------

    def post(self, path: str, body: dict) -> tuple[int, dict]:
        """`POST /api/video/...`: the sub-address picks the route; `WriteError` carries the refusal."""
        parts = path.rstrip("/").split("/")[3:]   # after "", "api", "video"
        try:
            if parts == ["make"]:
                return self.make(body)
            if parts == ["check"]:
                return self.check(body)
            if parts == ["script"]:
                return self.script(body)
            if parts == ["pick"]:
                return self.pick(body)
            if len(parts) == 3 and parts[0] == "file" and parts[2] == "pick":
                folder = self._folder_of(unquote(parts[1]))
                if folder is None or folder.parent != make.makes_dir(self.root):
                    # stand-in words (picks page)
                    raise WriteError(404, "there is no such make")
                return self.pick(body, folder)
            if parts == ["film"]:
                return self.film(body)
            if parts == ["voice"]:
                return self.voice(body)
            if parts == ["note"]:
                return self.note(body)
            if parts == ["keep"]:
                return self.keep(body)
            if parts == ["rules"]:
                return self.rules(body)
            if len(parts) == 3 and parts[0] == "notes" and parts[2] == "part":
                return self.note_part(parts[1], body)
            if parts == ["frame"]:
                return self.frame(body)
            if len(parts) == 3 and parts[0] == "file" and parts[2] == "frame":
                return self.still(unquote(parts[1]), body)
        except (make.MakeError, rules_mod.RulesError, helpers.HelperError, check.CheckError, media.MediaError) as e:
            raise _refuse(e) from None
        # stand-in words (picks page)
        raise WriteError(404, "not found")

    def _spawn(self, what: str, argv: list[str]) -> tuple[int, dict]:
        """Starts `python -m gatekeeper video ARGV` for this copy and answers 202 as soon as the process is started."""
        copy = self.root.resolve()
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                # stand-in words (picks page)
                raise WriteError(409, f"{self._what} is already running; wait for it to end")
            src = str(Path(__file__).resolve().parents[2])
            env = crew.child_env(PYTHONPATH=src + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
            logs = self._home() / "video"
            try:
                logs.mkdir(parents=True, exist_ok=True)
                log = logs / f"runner-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
                with open(log, "w", encoding="utf-8") as out:
                    proc = subprocess.Popen([sys.executable, "-m", "gatekeeper", "video", argv[0], str(copy), *argv[1:]],
                                            stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, env=env)
            except OSError as e:
                # stand-in words (picks page)
                raise WriteError(500, f"the step could not be started ({e.strerror or e})") from None
            self._proc, self._what, self._last = proc, what, None
            threading.Thread(target=self._reap, args=(proc, what, log), daemon=True).start()
        return 202, {"ok": True, "what": what, "pid": proc.pid}

    def _reap(self, proc, what: str, log: Path) -> None:
        code = proc.wait()
        try:
            lines = [x.strip() for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
        except OSError:
            lines = []
        line = (lines[-1] if lines else "").removeprefix("error: ")
        with self._lock:
            if self._proc is proc:
                self._last = {"what": what, "ok": code == 0, "line": line}

    def _claude_argv(self, body: dict, helper: bool = True) -> list[str]:
        argv: list[str] = []
        if helper:
            argv += ["--claude", claude_command()]
        for name, flag, bounds in (("minutes", "--minutes", MINUTES), ("cap_usd", "--cap-usd", CAP_USD)):
            value = _number(body, name, bounds)
            if value is not None:
                argv += [flag, f"{value:g}"]
        return argv

    def make(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/make`: starts the next step of the newest make (or of a new one) and answers 202. `{"step"}` names
        a step (script, moments, film, picks, render); `{"new": true}` starts a new make; `address_base` fills the empty film
        addresses; `redraft` drafts the script again; `first_options` and `no_helpers` go to the render. 409 when a step runs;
        422 when the step cannot start, with the reason."""
        _fields(body, {"step", "new", "address_base", "redraft", "first_options", "no_helpers", "limit_seconds", "minutes", "cap_usd"},
                "make")
        checkout = self._need_checkout()
        step = body.get("step")
        if step is not None and step not in STEPS:
            # stand-in words (picks page)
            raise WriteError(422, "step must be one of " + ", ".join(STEPS))
        new, redraft = _flag(body, "new"), _flag(body, "redraft")
        first_options, no_helpers = _flag(body, "first_options"), _flag(body, "no_helpers")
        base = body.get("address_base")
        if base is not None and (not isinstance(base, str) or not re.fullmatch(r"https?://[^\s]{1,300}", base)):
            # stand-in words (picks page)
            raise WriteError(422, "address_base must be an http or https address")
        limit = _number(body, "limit_seconds", (1.0, 36000.0))
        self._claude_argv(body)   # the numbers are checked whichever step runs
        if self.running() is not None:
            # stand-in words (picks page)
            raise WriteError(409, f"{self._what} is already running; wait for it to end")
        mk = make.newest(self.root)
        if step is None:
            step = self._next_step(mk, checkout, new)
        needs_claude = step in ("script",) or (step == "render" and not no_helpers)
        why = self.why_not(needs_claude)
        if why:
            raise WriteError(422, why)
        project = ["--project", str(checkout)]
        if step == "script":
            have = make.load_script(checkout) is not None
            if have and redraft and mk is not None and not new:
                argv = ["script", *project, "--redraft", *self._claude_argv(body)]
            elif not have or new:
                argv = ["make", *project, *(["--new"] if new else []), *self._claude_argv(body)]
            else:
                # stand-in words (picks page)
                raise WriteError(422, "there is a script already: edit it, or draft again with redraft")
            if limit is not None:
                argv += ["--limit-seconds", f"{limit:g}"]
        elif step == "moments":
            argv = ["moments", *project]
        elif step == "film":
            argv = ["film", *project, *(["--address-base", base] if base else [])]
        elif step == "picks":
            argv = ["picks", *project]
        else:
            argv = ["render", *project, *self._claude_argv(body, not no_helpers),
                    *(["--first-options"] if first_options else []), *(["--no-helpers"] if no_helpers else [])]
        return self._spawn(step, argv)

    def _next_step(self, mk, checkout, new: bool) -> str:
        if mk is None or new:
            return "script"
        steps = make.refresh(mk, checkout)["steps"]
        script = make.load_script(checkout)
        if script is None:
            return "script"
        if not make.is_approved(script):
            # stand-in words (picks page)
            raise WriteError(422, "the script needs a person's approval first (POST /api/video/script with action approve)")
        if steps["moments"]["state"] != "done":
            return "moments"
        if steps["film"]["state"] != "done":
            return "film"
        if steps["picks"]["state"] == "needs a person":
            if not (mk / "picks.html").is_file():
                return "picks"
            # stand-in words (picks page)
            raise WriteError(422, "pick each open choice on the picks page first")
        if steps["render"]["state"] != "done":
            return "render"
        # stand-in words (picks page)
        raise WriteError(422, "every step is done; give step render to make another cut, or new to start a new make")

    def check(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/check`: `{"file"}` (a path on this laptop), `{"url"}` (an address of a video file; one that points at
        this machine or a private network is refused) or `{"make", "cut"}` (a cut of a make, with its own timed lines); detached,
        202."""
        _fields(body, {"file", "url", "make", "cut", "transcript", "limit_seconds", "product", "no_helpers", "minutes", "cap_usd"},
                "check")
        checkout = self._need_checkout()
        given = [k for k in ("file", "url", "make") if k in body]
        if len(given) != 1 or ("make" in body) != ("cut" in body):
            # stand-in words (picks page)
            raise WriteError(422, "give one of file, url, or make with cut")
        argv = ["check", "--project", str(checkout)]
        transcript = None
        if "file" in body:
            file = _text(body, "file", 1000)
            if not os.path.isabs(file) or not Path(file).is_file():
                # stand-in words (picks page)
                raise WriteError(422, f"there is no video file at {file}: give the whole path of a file on this laptop")
            argv += ["--file", file]
        elif "url" in body:
            url = _text(body, "url", 2000)
            try:
                check._check_link(url)
            except check.CheckError as e:
                raise _refuse(e) from None
            argv += ["--url", url]
        else:
            make_id, cut = _text(body, "make", 80), _text(body, "cut", 80)
            folder = make.makes_dir(self.root) / make_id
            if not ID.fullmatch(make_id) or not folder.is_dir() or not CUT.fullmatch(cut) or not (folder / cut).is_file():
                # stand-in words (picks page)
                raise WriteError(422, "there is no such cut of that make")
            argv += ["--file", str(folder / cut)]
            srt = folder / (cut[:-4] + ".srt")
            transcript = str(srt) if srt.is_file() else None
        if "transcript" in body:
            transcript = _text(body, "transcript", 1000)
            if not os.path.isabs(transcript) or not Path(transcript).is_file():
                # stand-in words (picks page)
                raise WriteError(422, f"there is no transcript file at {transcript}")
        if transcript:
            argv += ["--transcript", transcript]
        limit = _number(body, "limit_seconds", (1.0, 36000.0))
        if limit is not None:
            argv += ["--limit-seconds", f"{limit:g}"]
        if "product" in body:
            argv += ["--product", _text(body, "product", 80)]
        no_helpers = _flag(body, "no_helpers")
        why = self.why_not(not no_helpers)
        if why:
            raise WriteError(422, why)
        argv += [*self._claude_argv(body, not no_helpers), *(["--no-helpers"] if no_helpers else [])]
        return self._spawn("check", argv)

    def script(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/script`: `{"action": "edit", "id", "words"}`, `"add"` (`id` is the line it goes after, `words`), `"drop"`
        (`id`) or `"approve"` (by the page server's person). Each change clears the approval; 200 with the lines."""
        _fields(body, {"action", "id", "words"}, "script")
        checkout = self._need_checkout()
        if self.running() is not None:
            # stand-in words (picks page)
            raise WriteError(409, f"{self._what} is running, so the script is not changed now")
        action = body.get("action")
        mk = make.newest(self.root)
        if action == "edit":
            make.edit_line(checkout, _text(body, "id", 20), _text(body, "words", 1000), mk)
        elif action == "add":
            new = make.add_after(checkout, _text(body, "id", 20), _text(body, "words", 1000), mk)
        elif action == "drop":
            make.drop_line(checkout, _text(body, "id", 20), mk)
        elif action == "approve":
            if self.person is None:
                # stand-in words (picks page)
                raise WriteError(422, "this page server was started without --person, so nobody can approve the script; "
                                      "start the page server with --person NAME")
            self._may_confirm()
            make.approve(checkout, self.person, mk)
        else:
            # stand-in words (picks page)
            raise WriteError(422, "action must be edit, add, drop or approve")
        script = make.load_script(checkout)
        out = {"ok": True, "approved": make.is_approved(script), "lines": script["lines"]}
        if action == "add":
            out["added"] = new
        return 200, out

    def _may_confirm(self) -> None:
        """The app's own gate for who may confirm on this laptop (`AppWrites.passkey_state`, the same state the page reads
        before `App.signDraft`): the page server's person must have a passkey admitted for this page. A person admitted with
        GitHub confirms in the desktop app, which has no way to approve a script, so a browser's request is refused (403) and
        the command line (`video script DIR --approve --person NAME`) is the way. A signature of the script file itself is not
        asked for (docs/video.md, "A stated limit")."""
        if self.writes is None:
            # stand-in words (picks page)
            raise WriteError(403, "this page server cannot tell who may confirm, so the script is not approved here")
        try:
            state = self.writes.passkey_state()[1]["state"]
        except WriteError as e:
            raise WriteError(403, e.reason) from None
        if state == "admitted":
            return
        if state == "github":
            # stand-in words (picks page)
            raise WriteError(403, f"{self.person} confirms changes in the desktop app, not in a browser, so the words are not "
                                  "approved here; approve them on the command line (video script DIR --approve --person NAME)")
        # stand-in words (picks page)
        raise WriteError(403, f"{self.person} has no admitted passkey on this page, so nothing can be confirmed here yet")

    def pick(self, body: dict, mk: Path | None = None) -> tuple[int, dict]:
        """`POST /api/video/pick` (also `/api/video/file/<make>/pick`, the address the picks page posts to): `{"moment",
        "option"}`; saves the pick in `moments.toml`."""
        _fields(body, {"moment", "option"}, "pick")
        checkout = self._need_checkout()
        moment, option = _text(body, "moment", 20), _text(body, "option", 40)
        if self.running() is not None:
            # stand-in words (picks page)
            raise WriteError(409, f"{self._what} is running, so nothing is picked now")
        make.pick(checkout, moment, option, mk or make.newest(self.root))
        return 200, {"ok": True, "moment": moment, "option": option}

    def film(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/film`: `{"id", "address"}` sets the address of one entry of `film.toml` (an http or https address;
        an empty address clears it). 409 while a step runs."""
        _fields(body, {"id", "address"}, "film")
        checkout = self._need_checkout()
        entry = _text(body, "id", 40)
        address = body.get("address")
        if not isinstance(address, str):
            # stand-in words (picks page)
            raise WriteError(422, "address must be text")
        address = address.strip()
        where = urlsplit(address)
        if address and (where.scheme not in ("http", "https") or not where.netloc or len(address) > 500
                        or any(ord(c) < 33 for c in address)):
            # stand-in words (picks page)
            raise WriteError(422, "address must be an http or https address")
        if self.running() is not None:
            # stand-in words (picks page)
            raise WriteError(409, f"{self._what} is running, so no address is changed now")
        entries = make.load_film(checkout)
        for e in entries:
            if e["id"] == entry:
                changed = e["address"] != address
                e["address"] = address
                make.save_film(checkout, entries)
                mk = make.newest(self.root)
                if changed and mk is not None:   # the clip was filmed from the old address: film it again
                    clip = make.clip_of(mk, e)
                    for old in (clip, clip.with_suffix(".png")):
                        old.unlink(missing_ok=True)
                return 200, {"ok": True, "id": entry, "address": address}
        # stand-in words (picks page)
        raise WriteError(404, f"there is no film entry {entry}")

    def voice(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/voice`: `{"path"}` (a file is one take, a folder is one clip for each line; the route looks which),
        or `{"take": path}` / `{"clips": folder}` to say which; on this laptop; the moments are re-timed to it."""
        _fields(body, {"take", "clips", "path"}, "voice")
        checkout = self._need_checkout()
        if sum(k in body for k in ("take", "clips", "path")) != 1:
            # stand-in words (picks page)
            raise WriteError(422, "give one of path, take or clips")
        if self.running() is not None:
            # stand-in words (picks page)
            raise WriteError(409, f"{self._what} is running, so the voice is not changed now")
        name = next(k for k in ("take", "clips", "path") if k in body)
        path = _text(body, name, 1000)
        if name == "path":   # a file is one take, a folder is one clip for each line: the stat decides, not the screen
            name = "take" if Path(path).is_file() else "clips"
        if not os.path.isabs(path) or not (Path(path).is_file() if name == "take" else Path(path).is_dir()):
            # stand-in words (picks page)
            raise WriteError(422, f"there is no {'recording' if name == 'take' else 'folder'} at {path}: give the whole path")
        why = self.why_not(False)
        if why:
            raise WriteError(422, why)
        lengths = make.record_voice(self.root, checkout, make.current(self.root), **{name: path})
        return 200, {"ok": True, "lines": len(lengths), "seconds": round(sum(lengths.values()), 2)}

    def note(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/note`: `{"at": "0:41", "words", "check"?}` adds a note. With a working `claude` a reviewer asks in the
        background whether it should be a rule (`ask`: false saves the note only); the proposal appears on the note."""
        _fields(body, {"at", "words", "check", "ask"}, "note")
        checkout = self._need_checkout()
        at = helpers.parse_at(_text(body, "at", 20))
        words = _text(body, "words", helpers.WORDS_MAX)
        check_id = _text(body, "check", 80, required=False) or None
        if check_id:
            check.report_of(self.root, check_id)
        ask = body.get("ask", True)
        if not isinstance(ask, bool):
            # stand-in words (picks page)
            raise WriteError(422, "ask must be true or false")
        note = helpers.add_note(checkout, at, words, self.person or "team", check_id)
        asking = "no"
        if ask:
            why = self._claude.why_not(claude_command())
            if why is None:
                asking = "yes"
                threading.Thread(target=self._propose, args=(checkout, note), daemon=True).start()
            else:
                asking = why
        return 201, {"ok": True, "note": note["id"], "at": codechecks.mmss(at), "asking": asking}

    def _propose(self, checkout: Path, note: dict) -> None:
        try:
            helpers.propose(self.root, checkout, note, claude=claude_command())
        except Exception as e:  # a note stays saved whatever the helper does
            print(f"video note {note['id']}: no proposal ({type(e).__name__})", flush=True)

    def keep(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/keep`: `{"note": "N1", "yes": true}` adds the note as a team rule (the helper's words, or `words`);
        `{"note": "N1", "no": true}` leaves it."""
        _fields(body, {"note", "yes", "no", "words"}, "keep")
        checkout = self._need_checkout()
        note = _text(body, "note", 20)
        yes, no = _flag(body, "yes"), _flag(body, "no")
        if yes == no:
            # stand-in words (picks page)
            raise WriteError(422, "give yes or no, one of them true")
        words = _text(body, "words", helpers.WORDS_MAX, required=False) or None
        rid = helpers.keep(checkout, note, yes, words)
        return 200, {"ok": True, "note": note, "rule": rid or None}

    def rules(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/rules`: `{"action": "on"|"off"|"drop", "id"}`, `"edit"` (`id` with `words`, `why`, `check` or `scope`)
        or `"add"` (`words`, `why`, `check`, `scope`?). 200 with the rules; `--init` happens first when the team has no list."""
        _fields(body, {"action", "id", "words", "why", "check", "scope"}, "rules")
        checkout = self._need_checkout()
        action = body.get("action")
        if action not in ("on", "off", "drop", "edit", "add"):
            # stand-in words (picks page)
            raise WriteError(422, "action must be on, off, drop, edit or add")
        if not rules_mod.rules_path(checkout).is_file():
            rules_mod.init(checkout)
        new = None
        if action in ("on", "off"):
            rules_mod.set_on(checkout, _text(body, "id", 10), action == "on")
        elif action == "drop":
            rules_mod.drop(checkout, _text(body, "id", 10))
        elif action == "edit":
            rules_mod.edit(checkout, _text(body, "id", 10), *(_text(body, k, 300, required=False) or None
                                                                  for k in ("words", "why", "check", "scope")))
        else:
            new = rules_mod.add(checkout, _text(body, "words", 300), _text(body, "why", 300), _text(body, "check", 40),
                                _text(body, "scope", 20, required=False) or "any team")
        out = {"ok": True, "rules": self._rules(checkout)}
        if new:
            out["added"] = new
        return 200, out

    def _check_note(self, note_id: str) -> dict | None:
        """The note `<check id>:<index>` of a check's report, or None."""
        check_id, _, index = note_id.rpartition(":")
        if not check_id or not re.fullmatch(r"[0-9]{1,6}", index) or not ID.fullmatch(check_id):
            return None
        try:
            report = check.report_of(self.root, check_id)
        except check.CheckError:
            return None
        notes = report["notes"]
        return notes[int(index)] if int(index) < len(notes) else None

    def note_part(self, note_id: str, body: dict) -> tuple[int, dict]:
        """`POST /api/video/notes/<note id>/part`: a drafted change that adds one part, from the note; saved as a Notes suggestion
        file (the way a Talk draft is) and answered with its id, so a person reads it in New change and confirms it there. Nothing
        is written to the plan."""
        _fields(body, set(), "this route")
        from .. import assistant, talk
        from datetime import datetime, timezone
        import secrets
        checkout = self._need_checkout()
        note_id = unquote(note_id)
        rule_words = ""
        if NOTE_ID.fullmatch(note_id):
            try:
                note = helpers.find_note(helpers.load_notes(checkout), note_id)
            except helpers.HelperError:
                # stand-in words (picks page)
                raise WriteError(404, "there is no such note") from None
            said = note["words"]
        else:
            note = self._check_note(note_id)
            if note is None:
                # stand-in words (picks page)
                raise WriteError(404, "there is no such note")
            said = note["says"]
            rule_words = {r["id"]: r["words"] for r in rules_mod.load_or_starter(checkout)["rules"]}.get(note["rule"], "")
        state = talk.state_for(self.data)
        if state is None:
            # stand-in words (picks page)
            raise WriteError(422, "there is no current version of the product, so no change can be drafted")
        at = codechecks.mmss(note["at"])
        title = said if len(said) <= 80 else said[:79].rstrip() + "…"
        # stand-in words (picks page)
        description = f"From the check's note on the demo video at {at}: {said} The rule: {rule_words}" if rule_words \
            else f"From the team's note on the demo video at {at}: {said}"
        # stand-in words (picks page)
        sentence = f"Add a part for the note at {at}: {title}"[:200]
        if rule_words:
            # stand-in words (picks page)
            reason = f"The check noted this on the demo video at {at}: {said}"
        else:
            # stand-in words (picks page)
            reason = f"The team wrote this note on the demo video at {at}: {said}"
        raw = {"fits": True, "why_not": "", "sentence": sentence, "reason": reason, "product": state["product"],
               "parts": [{"part": p["id"], "keep": True, "drop_reason": "", "quote": ""} for p in state["parts"] if p["under"] is None],
               "new_parts": [{"title": title, "description": description[:1000], "quote": ""}]}
        try:
            change = assistant.validate(raw, state, f"{at} {said}")
        except assistant.SuggestionError as e:
            # stand-in words (picks page)
            raise WriteError(422, f"the note cannot be drafted as a part: {e}") from None
        now = datetime.now(timezone.utc)
        sid = f"suggestion-{now:%Y%m%d%H%M%S}-{secrets.token_hex(4)}"
        version = talk._current(self.data.changes()["changes"])[0]["id"]
        self.writes._save_suggestion({
            "id": sid, "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "person": self.person or "", "version": version,
            "source": "video", "pasted": f"{at} {said}", "state": state, "status": "ready", "suggestion": change,
            "kind": "video", "note": note_id, "first": False})
        return 201, {"ok": True, "draft": sid, "note": note_id}


    # ---- pinning a frame (docs/pins.md; only with the switch `pins` on as well) ---------------------

    def _pins_on(self) -> bool:
        return switches.is_on("pins", self.root)

    def _frames(self) -> list[dict]:
        """The frames that were turned into pictures: `[{picture, folder, cut, name, moment, option, seconds, hash}]`."""
        try:
            got = json.loads((self._home() / "video" / FRAMES_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [f for f in got if isinstance(f, dict) and isinstance(f.get("picture"), str)] if isinstance(got, list) else []

    def _pinned(self, make_id: str) -> dict:
        """`GET /api/video/file/<make>/pinned`: `{"M1:screen": picture id}` for the stills of that make's picks page."""
        return {f"{f['moment']}:{f['option']}": f["picture"] for f in self._frames() if f.get("folder") == make_id and f.get("moment")}

    SAME_FRAME = ("folder", "cut", "name", "moment", "option", "seconds", "hash")

    def _known(self, entry: dict) -> str | None:
        """The picture already kept for the same frame (same place, time and bytes), so a second press adds no second picture."""
        return next((f["picture"] for f in self._frames() if all(f.get(k) == entry.get(k) for k in self.SAME_FRAME)), None)

    def _keep_frame(self, entry: dict) -> None:
        path = self._home() / "video" / FRAMES_FILE
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._frames() + [entry], indent=1), encoding="utf-8")
            os.replace(tmp, path)

    def _make_picture(self, data: bytes, ext: str, seconds: float | None, entry: dict) -> tuple[int, dict]:
        """Stores the image, records it as a Picture of the source `video-frame` and keeps which frame it is."""
        if self.person is None:
            # stand-in words (picks page)
            raise WriteError(503, "this page server was started without --person, so a picture cannot be recorded")
        store = getattr(pictures, "store_bytes", None)
        if store is None:
            return 501, {"error": "not built yet"}
        if not data or len(data) > pins.MAX_PICTURE_BYTES:
            # stand-in words (picks page)
            raise WriteError(422, "the frame is empty or too big to keep")
        try:
            stored = store(self.root, data)
            entry = {**entry, "seconds": seconds, "hash": stored["hash"]}
            with self._lock:
                known = self._known(entry)
            if known:
                return 200, {"picture": known}
            picture = pins.record_picture(self.root, hash=stored["hash"], ext=stored["ext"], width=stored["width"],
                                          height=stored["height"], source="video-frame", by=self.person,
                                          seconds=None if seconds is None else int(round(seconds)))
        except (pins.PinsError, ValueError) as e:
            raise WriteError(422, str(e)) from None
        self._keep_frame({**entry, "picture": picture})
        return 200, {"picture": picture}

    def frame(self, body: dict) -> tuple[int, dict]:
        """`POST /api/video/frame {"folder", "cut"?, "name"?, "seconds"}`: the frame of a cut at a time (folder is the make,
        `cut` the cut's number), or a check's own frame file (folder is the check, `name` the file), as a Picture."""
        if not self._pins_on():
            raise WriteError(405, "this address answers only GET")   # as an address the server does not know
        _fields(body, FRAME_FIELDS, "a frame")
        folder_id = _text(body, "folder", 60)
        folder = self._folder_of(folder_id)
        if folder is None:
            # stand-in words (picks page)
            raise WriteError(404, "there is no such make or check")
        seconds = _number(body, "seconds", (0.0, 86400.0))
        entry = {"folder": folder_id, "cut": None, "name": None, "moment": None, "option": None}
        if "name" in body:
            if "cut" in body:
                # stand-in words (picks page)
                raise WriteError(422, "give a cut or a frame's name, not both")
            name = _text(body, "name", 120)
            path = self._found(folder, name)
            ext = STILL_EXTS.get(path.suffix.lower()) if path else None
            if path is None or ext is None:
                # stand-in words (picks page)
                raise WriteError(404, "there is no such frame")
            if seconds is None and re.fullmatch(r"t=[0-9.]+\.jpg", name):
                seconds = media.frame_time(name)
            entry["name"] = name
            return self._make_picture(path.read_bytes(), ext, seconds, entry)
        cut = body.get("cut")
        if isinstance(cut, bool) or not isinstance(cut, int) or cut < 0:
            # stand-in words (picks page)
            raise WriteError(422, "cut must be the number of a cut")
        if seconds is None:
            # stand-in words (picks page)
            raise WriteError(422, "seconds must be a number")
        video = folder / f"cut-{cut}.mp4"
        if folder.parent != make.makes_dir(self.root) or not video.is_file():
            # stand-in words (picks page)
            raise WriteError(404, f"there is no cut {cut} in that make")
        if seconds > media.duration(video):
            # stand-in words (picks page)
            raise WriteError(422, "that time is past the end of the cut")
        with tempfile.TemporaryDirectory(prefix="frame-") as tmp:
            data = media.save_frame(video, seconds, tmp).read_bytes()
        entry["cut"] = cut
        return self._make_picture(data, "jpg", seconds, entry)

    def still(self, make_id: str, body: dict) -> tuple[int, dict]:
        """`POST /api/video/file/<make>/frame {"moment", "option"}`: a still on the picks page as a Picture."""
        if not self._pins_on():
            raise WriteError(405, "this address answers only GET")
        _fields(body, {"moment", "option"}, "a still")
        folder = self._folder_of(make_id)
        if folder is None or folder.parent != make.makes_dir(self.root):
            # stand-in words (picks page)
            raise WriteError(404, "there is no such make")
        moment, option = _text(body, "moment", 60), _text(body, "option", 60)
        name = f"{moment}-{option}.jpg"
        path = self._found(folder, name)
        if path is None or path.parent != folder / "picks":
            # stand-in words (picks page)
            raise WriteError(404, "there is no such still on the picks page")
        return self._make_picture(path.read_bytes(), "jpg", None, {"folder": make_id, "cut": None, "name": name,
                                                                    "moment": moment, "option": option})
