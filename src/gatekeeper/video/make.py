"""Making the demo video (docs/video.md, "Making the video"): a make is a folder with steps, each re-runnable.

The make's folder is `crew.home_of(copy)/video/makes/<id>/` (`state.json`, the helper's folder, voice clips, pieces and
cuts: this laptop only). The team's own files are in the project's checkout, in `demo-video/`: `script.toml` (the
lines and their approval), `script.md` (the lines as plain text), `moments.toml` (one moment for each line). The
script's draft is one helper call (`helpers.py`'s way of running `claude -p`); everything else here is ffmpeg and files.
`claude` has no default in any function here: a caller that has none to give gets an error, never a real `claude`.
"""

import base64
import hashlib
import html
import json
import math
import os
import shlex
import shutil
import tomllib
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from . import check as check_mod, helpers, media, rules as rules_mod, templates

SCRIPT_FILE, SCRIPT_TEXT, MOMENTS_FILE, FILM_FILE = "script.toml", "script.md", "moments.toml", "film.toml"
FILM_CLIPS = {"screen": 1, "split": 2}   # the kinds of moment that are filmed, and how many screens each takes
FILM_MIN_SECONDS = 4.0
FILM_TIMEOUT_BASE, FILM_TIMEOUT_PER = 120, 3
PREVIEW_SECONDS = 3.0
PREVIEW_WIDTH = 640
FILM_PAGE = Path(__file__).resolve().parent / "film_page.py"
STEPS = ("script", "film", "moments", "picks", "voice", "render", "notes")
STATES = ("not started", "done", "needs a person", "failed")
WORDS_PER_SECOND = 2.5     # a calm speaking pace: the script's length and the no-voice moments follow it
NO_VOICE_EXTRA = 1.0       # seconds added to a moment with no recorded voice
MIN_LINES, MAX_LINES, MAX_LINE = 3, 20, 300
LEAD, TAIL = 0.2, 0.3      # seconds of picture before and after a line's clip
SILENCE_DB, SILENCE_SECONDS = -30.0, 0.45   # `silencedetect`: below this level for this long is a break between lines
MIN_PIECE = 0.15           # a stretch of voice shorter than this between two silences is a click, not a line
VIDEO_CRF, VOICE_BITRATE = "18", "192k"
KINDS = templates.KINDS
SCRIPT_HEADER = "# the script of the demo video (docs/video.md); each line is approved by a person before it is recorded"
MOMENTS_HEADER = "# the moments of the demo video: one for each script line; a pick is the team's choice among the options"
FILM_HEADER = "# what to film for the demo video: one entry for each screen a moment shows; fill in each address (a page that is running)"


class MakeError(Exception):
    """One plain line."""


class NeedsPerson(MakeError):
    """A step that waits for a person (the approval, a pick): the same plain line, state `needs a person`."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_s = rules_mod._s


# ---- the make's folder and state ------------------------------------------------------------------

def makes_dir(copy) -> Path:
    return check_mod.home(copy) / "video" / "makes"


def newest(copy) -> Path | None:
    found = sorted(p for p in makes_dir(copy).glob("*/state.json")) if makes_dir(copy).is_dir() else []
    return found[-1].parent if found else None


def new_make(copy) -> Path:
    before = newest(copy)
    new_id = check_mod.new_id()
    while before and new_id <= before.name:      # two makes in one second still sort in the order they were made
        new_id = check_mod.new_id()
    mk = makes_dir(copy) / new_id
    mk.mkdir(parents=True)
    save_state(mk, {"id": mk.name, "at": _now(), "steps": {s: {"state": "not started", "reason": ""} for s in STEPS},
                    "limit_override": None, "voice": None, "cuts": [], "check": None})
    return mk


def current(copy, new: bool = False) -> Path:
    mk = None if new else newest(copy)
    return mk or new_make(copy)


def load_state(mk: Path) -> dict:
    try:
        return json.loads((mk / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # stand-in words (picks page)
        raise MakeError(f"cannot read {mk / 'state.json'}") from None


def save_state(mk: Path, state: dict) -> None:
    tmp = mk / f".state.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, mk / "state.json")


def set_step(mk: Path, name: str, state: str, reason: str = "", **outputs) -> None:
    data = load_state(mk)
    data["steps"][name] = {"state": state, "reason": reason, **outputs}
    save_state(mk, data)


# ---- the script file ------------------------------------------------------------------------------

def script_path(project) -> Path:
    return Path(project) / rules_mod.FOLDER / SCRIPT_FILE


def lines_hash(lines: list[dict]) -> str:
    return hashlib.sha256(json.dumps([[x["id"], x["words"]] for x in lines], ensure_ascii=False).encode("utf-8")).hexdigest()


def load_script(project) -> dict | None:
    """`{approved, approved_by, approved_at, sha256, line_next, lines}` from `demo-video/script.toml`; None when there is none."""
    path = script_path(project)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        # stand-in words (picks page)
        raise MakeError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    lines = data.get("line", [])
    if not isinstance(lines, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str)
                                              and isinstance(x.get("words"), str) for x in lines):
        # stand-in words (picks page)
        raise MakeError(f"{path} is not a script file")
    return {"approved": data.get("approved") is True, "approved_by": str(data.get("approved_by", "")),
            "approved_at": str(data.get("approved_at", "")), "sha256": str(data.get("sha256", "")),
            "line_next": int(data.get("line_next", len(lines) + 1)),
            "lines": [{"id": x["id"], "words": x["words"], "kind": x.get("kind", "words"), "shows": x.get("shows", "")}
                      for x in lines]}


def save_script(project, script: dict) -> None:
    """Writes `script.toml` and `script.md` (the lines as plain text, for the judge-read crew job to read as an entry file)."""
    out = [SCRIPT_HEADER, "", f"approved = {'true' if script['approved'] else 'false'}", f"approved_by = {_s(script['approved_by'])}",
           f"approved_at = {_s(script['approved_at'])}", f"sha256 = {_s(script['sha256'])}", f"line_next = {script['line_next']}"]
    for x in script["lines"]:
        out += ["", "[[line]]", f"id = {_s(x['id'])}", f"words = {_s(x['words'])}", f"kind = {_s(x['kind'])}", f"shows = {_s(x['shows'])}"]
    path = script_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    path.with_name(SCRIPT_TEXT).write_text("\n\n".join(x["words"] for x in script["lines"]) + "\n", encoding="utf-8")


def is_approved(script: dict | None) -> bool:
    return bool(script and script["approved"] and script["lines"] and script["sha256"] == lines_hash(script["lines"]))


def _need_script(project) -> dict:
    script = load_script(project)
    if script is None:
        # stand-in words (picks page)
        raise MakeError("there is no script yet: draft it with video script DIR")
    return script


def _changed(project, script: dict, mk: Path | None) -> None:
    """After any edit: the approval is gone, so a new one is needed."""
    script.update(approved=False, approved_by="", approved_at="", sha256="")
    save_script(project, script)
    if mk:
        # stand-in words (picks page)
        set_step(mk, "script", "needs a person", "the lines changed: approve them again")


def _clean_words(words: str) -> str:
    words = " ".join(str(words).split())
    if not 1 <= len(words) <= MAX_LINE:
        # stand-in words (picks page)
        raise MakeError(f"a line is 1 to {MAX_LINE} characters, not {len(words)}")
    return words


def _find(script: dict, line_id: str) -> int:
    for i, x in enumerate(script["lines"]):
        if x["id"] == line_id:
            return i
    # stand-in words (picks page)
    raise MakeError(f"there is no line {line_id} in the script")


def edit_line(project, line_id: str, words: str, mk: Path | None = None) -> None:
    script = _need_script(project)
    script["lines"][_find(script, line_id)]["words"] = _clean_words(words)
    _changed(project, script, mk)


def add_after(project, line_id: str, words: str, mk: Path | None = None) -> str:
    script = _need_script(project)
    at = _find(script, line_id)
    if len(script["lines"]) >= MAX_LINES:
        # stand-in words (picks page)
        raise MakeError(f"a script has at most {MAX_LINES} lines")
    new = f"L{script['line_next']}"
    script["line_next"] += 1
    script["lines"].insert(at + 1, {"id": new, "words": _clean_words(words), "kind": "words", "shows": ""})
    _changed(project, script, mk)
    return new


def drop_line(project, line_id: str, mk: Path | None = None) -> None:
    script = _need_script(project)
    del script["lines"][_find(script, line_id)]
    _changed(project, script, mk)


def approve(project, person: str, mk: Path | None = None) -> dict:
    """Records who approved, when, and the sha256 of the lines; a later change needs a new approval."""
    script = _need_script(project)
    person = " ".join(str(person or "").split())
    if not person:
        # stand-in words (picks page)
        raise MakeError("say who approves the script: --person NAME")
    if not script["lines"]:
        # stand-in words (picks page)
        raise MakeError("the script has no lines to approve")
    script.update(approved=True, approved_by=person, approved_at=_now(), sha256=lines_hash(script["lines"]))
    save_script(project, script)
    if mk:
        # stand-in words (picks page)
        set_step(mk, "script", "done", f"approved by {person}")
    return script


def show_script(script: dict | None) -> list[str]:
    if script is None:
        # stand-in words (picks page)
        return ["there is no script yet"]
    out = [f"{x['id']}  [{x['kind']}{' ' + x['shows'] if x['shows'] else ''}]  {x['words']}" for x in script["lines"]]
    # stand-in words (picks page)
    out.append(f"approved by {script['approved_by']} at {script['approved_at']}" if is_approved(script)
               else "not approved: the render needs your approval (video script DIR --approve --person NAME)")
    return out


def spoken_seconds(lines: list[dict]) -> float:
    return sum(len(x["words"].split()) for x in lines) / WORDS_PER_SECOND


# ---- step 1: the plan and the drafted script ------------------------------------------------------

def read_plan(copy, limit_seconds=None) -> dict:
    """What the helper may use: the idea's sentence and product statement, the live parts, the demo's steps and the
    event's length limit (from the signed event's required items; `limit_seconds` overrides)."""
    from .. import cli, crew, demostate
    from ..copy import Copy, CopyError
    try:
        conn = cli._open_read_only(Copy.open(copy))
    except (cli.CliError, CopyError) as e:
        raise MakeError(str(e)) from None
    try:
        ctx = crew.read_context(demostate.Reader(conn))
    except crew.CrewError as e:
        # stand-in words (picks page)
        raise MakeError(f"cannot plan the video: {e}") from None
    finally:
        conn.close()
    found = check_mod.limit_from_items(ctx["event"]["items"]) if ctx["event"] else None
    limit = float(limit_seconds) if limit_seconds else (found[1] if found else None)
    return {"idea": {"title": ctx["idea"]["title"], "text": ctx["idea"]["text"], "sentence": ctx["version"]["sentence"],
                     "product": ctx["version"]["product"]},
            "parts": [{"id": p["id"], "title": p["title"], "top": p["id"] in ctx["top_parts"]} for p in ctx["parts"]],
            "steps": [{"id": s["id"], "words": s["title"]} for s in ctx["steps"]],
            "limit_seconds": limit, "words_per_second": WORDS_PER_SECOND}


def check_draft(obj, plan: dict) -> list[dict]:
    """The drafted lines, or a `MakeError` with the reason (a draft that breaks a check is refused whole, never repaired)."""
    lines = obj.get("lines") if isinstance(obj, dict) else None
    if not isinstance(lines, list) or not MIN_LINES <= len(lines) <= MAX_LINES:
        # stand-in words (picks page)
        raise MakeError(f"the draft has {len(lines) if isinstance(lines, list) else 'no'} lines; a script has {MIN_LINES} to {MAX_LINES}")
    known = {s["id"] for s in plan["steps"]} | {p["id"] for p in plan["parts"]}
    out = []
    for n, x in enumerate(lines, 1):
        words = " ".join(x["words"].split()) if isinstance(x, dict) and isinstance(x.get("words"), str) else ""
        moment = x.get("moment") if isinstance(x, dict) else None
        if not 1 <= len(words) <= MAX_LINE:
            # stand-in words (picks page)
            raise MakeError(f"line {n} of the draft is {len(words)} characters; a line is 1 to {MAX_LINE}")
        if not isinstance(moment, dict) or moment.get("kind") not in KINDS or not isinstance(moment.get("shows", ""), str):
            # stand-in words (picks page)
            raise MakeError(f"line {n} of the draft has no usable moment (its kind is one of {', '.join(KINDS)})")
        if moment.get("shows", "") and moment["shows"] not in known:
            # stand-in words (picks page)
            raise MakeError(f"line {n} of the draft shows {moment['shows']!r}, which is no step or part of this plan")
        out.append({"id": f"L{n}", "words": words, "kind": moment["kind"], "shows": moment.get("shows", "")})
    limit = plan["limit_seconds"]
    if limit and spoken_seconds(out) > limit:
        # stand-in words (picks page)
        raise MakeError(f"the draft takes {spoken_seconds(out):.0f} seconds to say, over the limit of {limit:.0f}")
    return out


def draft_script(copy, project, mk: Path, *, claude: str, minutes: float, cap_usd: float, limit_seconds=None,
                 redraft: bool = False) -> dict:
    """One helper call drafts the lines. Refuses when a script is already there (unless `redraft`: the person's edits
    would be lost) and when the draft breaks a check (the step is then `failed` with the reason)."""
    from .. import crew
    if load_script(project) is not None and not redraft:
        # stand-in words (picks page)
        raise MakeError("there is a script already: edit it (--edit, --add-after, --drop), or draft again with --redraft")
    helpers.preflight(claude)
    plan = read_plan(copy, limit_seconds)
    where = mk / "script"
    shutil.rmtree(where, ignore_errors=True)
    where.mkdir(parents=True)
    (where / "plan.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    wanted = [r for r in rules_mod.load_or_starter(project)["rules"] if r["on"] and r["check"] == "transcript"]
    (where / "rules.txt").write_text("\n".join(f"{r['id']}: {r['words']}. Why it matters: {r['why']}" for r in wanted) or "(no rules)\n",
                                     encoding="utf-8")
    prompt = helpers.render("script.md", limit=f"{plan['limit_seconds']:.0f} seconds" if plan["limit_seconds"] else "none given")
    call = crew.Call(helpers.argv_for(claude, crew.split_budget(cap_usd, 1)), prompt, where, mk / "script.jsonl", mk / "script.log")
    stopped_by, cost = helpers.run_calls([call], [cap_usd], minutes, cap_usd)
    data = load_state(mk)
    data["limit_override"] = float(limit_seconds) if limit_seconds else None
    save_state(mk, data)
    try:
        if stopped_by:
            # stand-in words (picks page)
            raise MakeError(f"the helper was {stopped_by}, so there is no draft")
        if call.result is None or call.proc.returncode != 0 or call.result.get("is_error"):
            # stand-in words (picks page)
            raise MakeError("the helper gave no usable answer, so there is no draft")
        obj = helpers.object_with(call.text(), "lines")
        if obj is None:
            # stand-in words (picks page)
            raise MakeError("the helper's answer holds no script lines, so there is no draft")
        lines = check_draft(obj, plan)
    except MakeError as e:
        set_step(mk, "script", "failed", str(e), cost=round(cost, 4))
        raise
    script = {"approved": False, "approved_by": "", "approved_at": "", "sha256": "", "line_next": len(lines) + 1, "lines": lines}
    save_script(project, script)
    # stand-in words (picks page)
    set_step(mk, "script", "needs a person", "the drafted lines need your edits and your approval", cost=round(cost, 4))
    return script


# ---- step 3: the moments --------------------------------------------------------------------------

def moments_path(project) -> Path:
    return Path(project) / rules_mod.FOLDER / MOMENTS_FILE


def reading_seconds(words: str) -> float:
    return templates.whole_frames(len(words.split()) / WORDS_PER_SECOND + NO_VOICE_EXTRA)


def load_moments(project) -> dict | None:
    """`{script_sha256, moments: [{id, line, kind, shows, template, options, pick, seconds}]}`; None when there is none."""
    path = moments_path(project)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        # stand-in words (picks page)
        raise MakeError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    moments = data.get("moment", [])
    if not isinstance(moments, list) or not all(isinstance(m, dict) and isinstance(m.get("id"), str) and isinstance(m.get("line"), str)
                                                for m in moments):
        # stand-in words (picks page)
        raise MakeError(f"{path} is not a moments file")
    return {"script_sha256": str(data.get("script_sha256", "")),
            "moments": [{"id": m["id"], "line": m["line"], "kind": str(m.get("kind", "")), "shows": str(m.get("shows", "")),
                         "template": str(m.get("template", "")), "options": [str(o) for o in m.get("options", [])],
                         "pick": str(m.get("pick", "")), "seconds": float(m.get("seconds", 0))} for m in moments]}


def save_moments(project, data: dict) -> None:
    out = [MOMENTS_HEADER, "", f"script_sha256 = {_s(data['script_sha256'])}"]
    for m in data["moments"]:
        out += ["", "[[moment]]", f"id = {_s(m['id'])}", f"line = {_s(m['line'])}", f"kind = {_s(m['kind'])}", f"shows = {_s(m['shows'])}",
                f"template = {_s(m['template'])}", f"options = [{', '.join(_s(o) for o in m['options'])}]", f"pick = {_s(m['pick'])}",
                f"seconds = {float(m['seconds'])!r}"]
    path = moments_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _chosen(m: dict) -> str:
    """The template a moment uses: the pick, else the only option, else nothing yet (an open choice)."""
    return m["pick"] or (m["options"][0] if len(m["options"]) == 1 else "")


def build_moments(project, mk: Path | None = None) -> dict:
    """One moment for each line of the approved script. A pick already made stays when its line and option are still
    there; seconds are the reading-speed length until the voice step re-times them."""
    script = _need_script(project)
    if not is_approved(script):
        raise NeedsPerson(_not_approved())
    old = {m["line"]: m for m in (load_moments(project) or {"moments": []})["moments"]}
    moments = []
    for n, x in enumerate(script["lines"], 1):
        options = templates.names_for(x["kind"])
        before = old.get(x["id"])
        pick = before["pick"] if before and before["pick"] in options else ""
        m = {"id": f"M{n}", "line": x["id"], "kind": x["kind"], "shows": x["shows"], "template": "", "options": options,
             "pick": pick, "seconds": reading_seconds(x["words"])}
        m["template"] = _chosen(m)
        moments.append(m)
    data = {"script_sha256": script["sha256"], "moments": moments}
    save_moments(project, data)
    plan_film(project, data)
    if mk:
        refresh(mk, project)
    return data


def open_choices(data: dict | None) -> list[dict]:
    return [m for m in (data or {"moments": []})["moments"] if len(m["options"]) > 1 and not m["pick"]]


# ---- step 2: filming the team's own screens -------------------------------------------------------

def film_path(project) -> Path:
    return Path(project) / rules_mod.FOLDER / FILM_FILE


def load_film(project) -> list[dict]:
    """`[{id, moment, address, seconds, wait_for, clicks: [{selector, at}]}]`; empty when there is no film file."""
    path = film_path(project)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        # stand-in words (picks page)
        raise MakeError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    out = []
    for e in data.get("film", []):
        try:
            out.append({"id": str(e["id"]), "moment": str(e["moment"]), "address": str(e.get("address", "")),
                        "seconds": float(e.get("seconds", FILM_MIN_SECONDS)), "wait_for": str(e.get("wait_for", "")),
                        "clicks": [{"selector": str(c["selector"]), "at": float(c["at"])} for c in e.get("clicks", [])]})
        except (KeyError, TypeError, ValueError):
            # stand-in words (picks page)
            raise MakeError(f"{path} is not a film file") from None
    return out


def save_film(project, entries: list[dict]) -> None:
    out = [FILM_HEADER]
    for e in entries:
        clicks = ", ".join(f"{{ selector = {_s(c['selector'])}, at = {float(c['at'])!r} }}" for c in e["clicks"])
        out += ["", "[[film]]", f"id = {_s(e['id'])}", f"moment = {_s(e['moment'])}", f"address = {_s(e['address'])}",
                f"seconds = {float(e['seconds'])!r}", f"wait_for = {_s(e['wait_for'])}", f"clicks = [{clicks}]"]
    path = film_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def plan_film(project, moments: dict) -> list[dict]:
    """One entry for each screen a moment shows (`FILM_CLIPS`), written to `film.toml` with an empty address when new; an
    entry already there stays as the team left it, and one for a moment that is gone or no longer filmed is dropped."""
    old = load_film(project)
    next_n = max([int(e["id"][1:]) for e in old if e["id"][1:].isdigit()] + [0]) + 1
    entries = []
    for m in moments["moments"]:
        mine = [e for e in old if e["moment"] == m["id"]][:FILM_CLIPS.get(m["kind"], 0)]
        while len(mine) < FILM_CLIPS.get(m["kind"], 0):
            mine.append({"id": f"F{next_n}", "moment": m["id"], "address": "", "clicks": [], "wait_for": "",
                         "seconds": float(max(FILM_MIN_SECONDS, math.ceil(m["seconds"])))})
            next_n += 1
        entries += mine
    if entries or old:
        save_film(project, entries)
    return entries


def clip_of(mk: Path, entry: dict) -> Path:
    return mk / "clips" / f"{entry['id']}.mp4"


def _film_note() -> str:
    # stand-in words (picks page)
    return "add the address of each screen in demo-video/film.toml (or give one address: video film DIR --address-base URL)"


def film(project, mk: Path, address_base: str | None = None) -> list[dict]:
    """Films every entry of `film.toml` into `clips/<id>.mp4` and `clips/<id>.png`. An empty address is filled from
    `address_base` (the demo steps carry no page of their own, so every screen starts at that address); without one the
    step waits for a person. A clip that fails is named with its address and the page's error."""
    _, moments = _need_moments(project)
    entries = plan_film(project, moments)
    if address_base:
        for e in entries:
            e["address"] = e["address"] or address_base
        save_film(project, entries)
    try:
        if not entries:
            # stand-in words (picks page)
            set_step(mk, "film", "done", "no moment shows a screen")
            return entries
        if any(not e["address"] for e in entries):
            raise NeedsPerson(_film_note())
        failed = []
        for e in entries:
            where = urllib.parse.urlsplit(e["address"])
            if where.scheme not in ("http", "https") or not where.netloc:
                # stand-in words (picks page)
                failed.append(f"cannot film {e['id']}: {e['address']}: only http and https addresses are filmed")
                continue
            clip = clip_of(mk, e)
            clip.parent.mkdir(parents=True, exist_ok=True)
            for old in (clip, clip.with_suffix(".png")):
                old.unlink(missing_ok=True)
            args = ["--address", e["address"], "--seconds", f"{e['seconds']:.3f}", "--out", str(clip), "--still", str(clip.with_suffix(".png")),
                    "--clicks", json.dumps(e["clicks"])]
            if e["wait_for"]:
                args += ["--wait-for", e["wait_for"]]
            try:
                templates.run_script(FILM_PAGE, args, FILM_TIMEOUT_BASE + int(e["seconds"] * FILM_TIMEOUT_PER), f"film {e['id']}")
                if not clip.is_file() or not clip.with_suffix(".png").is_file():
                    # stand-in words (picks page)
                    raise media.MediaError(f"cannot film {e['id']}: {e['address']}: no clip was written")
            except media.MediaError as err:
                if "Playwright" in str(err):
                    raise
                failed.append(str(err))
        if failed:
            raise MakeError("; ".join(failed))
    except NeedsPerson as e:
        set_step(mk, "film", "needs a person", str(e))
        raise
    except (MakeError, media.MediaError) as e:
        set_step(mk, "film", "failed", str(e))
        raise
    # stand-in words (picks page)
    set_step(mk, "film", "done", f"{len(entries)} clips")
    return entries


def film_state(mk: Path, project, moments: dict) -> dict:
    """The film step as the files say it is (used by `refresh`); a recorded failure stays until the next try."""
    entries = load_film(project)
    if not entries:
        # stand-in words (picks page)
        return {"state": "done", "reason": "no moment shows a screen"}
    if any(not e["address"] for e in entries):
        return {"state": "needs a person", "reason": _film_note()}
    if all(clip_of(mk, e).is_file() for e in entries):
        # stand-in words (picks page)
        return {"state": "done", "reason": f"{len(entries)} clips"}
    failed = load_state(mk)["steps"]["film"]
    return failed if failed["state"] == "failed" else {"state": "not started", "reason": ""}


def clips_for(mk: Path, project, moment_id: str) -> list[str]:
    """The filmed clips of a moment that are there, in the order of `film.toml`."""
    return [str(clip_of(mk, e)) for e in load_film(project) if e["moment"] == moment_id and clip_of(mk, e).is_file()]


def template_moment(m: dict, words: str, mk: Path, project) -> dict:
    return {"id": m["id"], "line": m["line"], "kind": m["kind"], "shows": m["shows"], "words": words,
            "clips": clips_for(mk, project, m["id"])}


# ---- step 4: the picks ----------------------------------------------------------------------------

def pick(project, moment_id: str, option: str, mk: Path | None = None) -> None:
    """Saves the team's pick for a moment; refuses a moment or an option that is not there."""
    moments = load_moments(project)
    if moments is None:
        # stand-in words (picks page)
        raise MakeError("there are no moments yet (video moments DIR)")
    m = next((x for x in moments["moments"] if x["id"] == moment_id), None)
    if m is None:
        # stand-in words (picks page)
        raise MakeError(f"there is no moment {moment_id} (the moments are " + ", ".join(x["id"] for x in moments["moments"]) + ")")
    if option not in m["options"]:
        # stand-in words (picks page)
        raise MakeError(f"{option!r} is not an option of {moment_id} (its options are " + ", ".join(m["options"]) + ")")
    m["pick"] = m["template"] = option
    save_moments(project, moments)
    if mk:
        refresh(mk, project)


def _data_uri(path: Path, kind: str) -> str:
    return f"data:{kind};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _preview(m: dict, name: str, words: str, mk: Path, project, folder: Path, assets: dict) -> tuple[Path, Path]:
    """A 3-second preview of one option and a picture of it, both small enough to sit inside the page."""
    template = templates.TEMPLATES[name]
    big, small, still = folder / f"{m['id']}-{name}.mp4", folder / f"{m['id']}-{name}-small.mp4", folder / f"{m['id']}-{name}.jpg"
    template.draw(template_moment(m, words, mk, project), PREVIEW_SECONDS, big, assets)
    scale = f"scale={PREVIEW_WIDTH}:-2"
    media.run_ffmpeg(["-y", "-i", str(big), "-vf", scale, "-c:v", "libx264", "-crf", "30", "-pix_fmt", "yuv420p", "-an",
                      "-movflags", "+faststart", str(small)], "shrink a preview")
    media.run_ffmpeg(["-y", "-ss", f"{PREVIEW_SECONDS / 2:.2f}", "-i", str(big), "-frames:v", "1", "-vf", scale, "-q:v", "4", str(still)],
                     "take a still of a preview")
    return small, still


def build_picks(copy, project, mk: Path) -> Path | None:
    """Writes `picks.html` in the make's folder: each moment with more than one option as a row of its options side by
    side. Returns None when no moment has a choice."""
    media.tool("ffmpeg")
    script, moments = _need_moments(project)
    choices = [m for m in moments["moments"] if len(m["options"]) > 1]
    if not choices:
        return None
    words = {x["id"]: x["words"] for x in script["lines"]}
    folder = mk / "picks"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    assets = {"dir": mk, "warnings": []}
    rows = []
    for m in choices:
        cells = []
        for name in m["options"]:
            clip, still = _preview(m, name, words[m["line"]], mk, project, folder, assets)
            command = shlex.join(["python", "-m", "gatekeeper", "video", "pick", str(copy), "--project", str(project),
                                  "--moment", m["id"], "--option", name])
            cells.append(f'<div class="opt{" picked" if m["pick"] == name else ""}" data-moment="{html.escape(m["id"])}" data-option="{html.escape(name)}" '
                         f'data-command="{html.escape(command)}">'
                         f'<video muted loop playsinline preload="none" poster="{_data_uri(still, "image/jpeg")}" src="{_data_uri(clip, "video/mp4")}"></video>'
                         f'<div class="name">{html.escape(name)}</div><button class="pick">{PICK_LABEL}</button><div class="cmd" hidden></div></div>')
        rows.append(f'<section><h2>{html.escape(m["id"])} <span>{html.escape(m["kind"])}</span></h2><div class="row">{"".join(cells)}</div>'
                    f'<p class="line">{html.escape(words[m["line"]])}</p></section>')
    page = mk / "picks.html"
    page.write_text(PICKS_PAGE.replace("@@ROWS@@", "\n".join(rows)), encoding="utf-8")
    return page


# stand-in words (picks page): every word of the picks page below and the label of its button
PICK_LABEL = "Pick this"
PICKS_PAGE = """<!doctype html>
<meta charset="utf-8">
<title>Pick how each moment looks</title>
<style>
body{margin:0;padding:40px;background:#0F1012;color:#E8E9EC;font:16px/1.4 system-ui,sans-serif}
h1{font:600 28px/1.2 Georgia,serif;margin:0 0 6px} p.top{color:#A0A3AC;margin:0 0 32px}
section{margin-bottom:40px} h2{font:600 18px/1.2 Georgia,serif;margin:0 0 12px} h2 span{color:#7D808A;font:400 14px system-ui,sans-serif}
.row{display:flex;gap:20px;flex-wrap:wrap} .opt{width:400px;background:#16171B;border:1px solid #23252A;border-radius:10px;padding:12px}
.opt.picked{border-color:#8C9EFF} video{width:100%;display:block;border-radius:6px;background:#08090A;cursor:pointer}
.name{margin:10px 0 8px;font-weight:600} button{background:#5B6CF0;color:#fff;border:0;border-radius:6px;height:32px;padding:0 14px;font:600 13px system-ui;cursor:pointer}
.stillbox{position:relative}.dot{position:absolute;transform:translate(-50%,-50%);min-width:20px;height:20px;border-radius:10px;background:#8C9EFF;color:#08090A;font:600 12px/20px system-ui;text-align:center;pointer-events:none}
.pinbtn{background:#23252A;margin-left:8px}.pinlist{margin-top:8px;color:#A0A3AC;font-size:13px}.pinlist a{color:#8C9EFF}
.cmd{margin-top:10px;font:12px/1.5 ui-monospace,monospace;color:#A0A3AC;word-break:break-all;user-select:all} .line{color:#A0A3AC;margin:12px 0 0;max-width:840px}
</style>
<h1>Pick how each moment looks</h1>
<p class="top">Point at a picture to see it move. Press the button under the one you want.</p>
@@ROWS@@
<script>
const here = location.protocol !== "file:";
document.querySelectorAll("video").forEach((v) => {
  v.addEventListener("mouseenter", () => v.play());
  v.addEventListener("mouseleave", () => { v.pause(); v.currentTime = 0; });
  v.addEventListener("click", () => (v.paused ? v.play() : v.pause()));
});
document.querySelectorAll(".opt").forEach((o) => {
  o.querySelector("button").addEventListener("click", async () => {
    if (!here) {
      const c = o.querySelector(".cmd");
      c.hidden = false;
      c.textContent = o.dataset.command;
      return;
    }
    const r = await fetch("pick", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({moment: o.dataset.moment, option: o.dataset.option})});
    if (r.ok) {
      o.parentElement.querySelectorAll(".opt").forEach((x) => x.classList.remove("picked"));
      o.classList.add("picked");
    } else {
      const c = o.querySelector(".cmd");
      c.hidden = false;
      c.textContent = (await r.text()).slice(0, 300);
    }
  });
});
// pins (switch `pins`): the page server answers `pinned` only with pins on; a page opened as a file or with pins off shows nothing new
// stand-in words (picks page)
const PW = {pin: "Pin this still", open: "Open it to pin", none: "No pins yet.", failed: "This still could not be pinned."};
async function pinsOn() {
  if (!here) return;
  const r = await fetch("pinned").catch(() => null);
  if (!r || !r.ok) return;
  const known = await r.json();
  document.querySelectorAll(".opt").forEach((o) => {
    const box = document.createElement("div");
    box.className = "stillbox";
    const v = o.querySelector("video");
    v.parentNode.insertBefore(box, v);
    box.appendChild(v);
    const b = document.createElement("button");
    b.className = "pinbtn";
    b.textContent = PW.pin;
    o.querySelector("button.pick").after(b);
    const list = document.createElement("div");
    list.className = "pinlist";
    o.appendChild(list);
    o.dataset.picture = known[o.dataset.moment + ":" + o.dataset.option] || "";
    b.addEventListener("click", async () => {
      const a = await fetch("frame", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({moment: o.dataset.moment, option: o.dataset.option})});
      if (a.ok) { o.dataset.picture = (await a.json()).picture; drawPins(); } else { list.textContent = PW.failed; }
    });
  });
  async function drawPins() {
    const got = await fetch("/api/pins").then((x) => (x.ok ? x.json() : null)).catch(() => null);
    document.querySelectorAll(".opt").forEach((o) => {
      const id = o.dataset.picture, list = o.querySelector(".pinlist"), box = o.querySelector(".stillbox");
      if (!list || !id) return;
      box.querySelectorAll(".dot").forEach((d) => d.remove());
      list.textContent = "";
      const link = document.createElement("a");
      link.href = "/#/pins/" + encodeURIComponent(id);
      link.target = "_blank";
      link.textContent = PW.open;
      list.appendChild(link);
      const mine = ((got && got.pins) || []).filter((p) => p.picture === id && p.state !== "done" && p.state !== "wont");
      if (!mine.length) list.appendChild(document.createTextNode(" · " + PW.none));
      mine.forEach((p) => {
        const d = document.createElement("span");
        d.className = "dot";
        d.style.left = (Number(p.x) + Number(p.w) / 2) * 100 + "%";
        d.style.top = (Number(p.y) + Number(p.h) / 2) * 100 + "%";
        d.textContent = p.n;
        box.appendChild(d);
        const line = document.createElement("div");
        line.textContent = p.n + ". " + p.words;
        list.appendChild(line);
      });
    });
  }
  drawPins();
}
pinsOn();
</script>
"""


def _not_approved() -> str:
    # stand-in words (picks page)
    return "the script is not approved: read it (video script DIR --show), then approve it with video script DIR --approve --person NAME"


def refresh(mk: Path, project) -> dict:
    """The steps that follow from the team's files (script, moments, picks) brought up to date; returns the state."""
    data = load_state(mk)
    steps = data["steps"]
    script = load_script(project)
    if is_approved(script):
        # stand-in words (picks page)
        steps["script"] = {"state": "done", "reason": f"approved by {script['approved_by']}"}
    elif script is not None and steps["script"]["state"] != "failed":
        # stand-in words (picks page)
        steps["script"] = {"state": "needs a person", "reason": steps["script"].get("reason") or "the lines need your approval"}
    moments = load_moments(project)
    if moments and script and moments["script_sha256"] == script["sha256"] and is_approved(script):
        # stand-in words (picks page)
        steps["moments"] = {"state": "done", "reason": f"{len(moments['moments'])} moments"}
        steps["film"] = film_state(mk, project, moments)
        choices = open_choices(moments)
        # stand-in words (picks page)
        steps["picks"] = ({"state": "needs a person", "reason": "open choices: " + ", ".join(m["id"] for m in choices)} if choices
                          else {"state": "done", "reason": ""})
    elif moments:
        steps["moments"] = {"state": "not started", "reason": ""}   # the script changed since: build them again
        steps["picks"] = {"state": "not started", "reason": ""}
    steps["voice"] = ({"state": "done", "reason": data["voice"]["mode"]} if data.get("voice")
                      else {"state": "not started", "reason": steps["voice"].get("reason", "")})
    save_state(mk, data)
    return data


def status_lines(mk: Path, project) -> list[str]:
    data = refresh(mk, project)
    out = [f"make {data['id']}"]
    for name in STEPS:
        s = data["steps"][name]
        out.append(f"  {name:<8} {s['state']}" + (f": {s['reason']}" if s.get("reason") else ""))
    return out


# ---- step 5: the voice ----------------------------------------------------------------------------

def _need_moments(project) -> tuple[dict, dict]:
    script = _need_script(project)
    if not is_approved(script):
        raise NeedsPerson(_not_approved())
    moments = load_moments(project)
    if moments is None or moments["script_sha256"] != script["sha256"]:
        moments = build_moments(project)
    return script, moments


def split_take(take: Path, count: int, folder: Path) -> list[Path]:
    """One recorded take cut into one file for each stretch of speech between silences; refuses when the count is not `count`."""
    total = media.duration(take)
    pieces, cursor = [], 0.0
    for start, end in media.silences(take, SILENCE_DB, SILENCE_SECONDS):
        if start - cursor >= MIN_PIECE:
            pieces.append((cursor, start))
        cursor = max(cursor, end)
    if total - cursor >= MIN_PIECE:
        pieces.append((cursor, total))
    if len(pieces) != count:
        # stand-in words (picks page)
        raise MakeError(f"the take splits into {len(pieces)} pieces at its silences, but the script has {count} lines: "
                        "record the lines with a clear pause between them, or give one clip for each line with --clips FOLDER")
    return [_cut_audio(take, a, b, folder / f"piece-{i}.wav") for i, (a, b) in enumerate(pieces, 1)]


def _cut_audio(src: Path, a: float, b: float, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    media.run_ffmpeg(["-y", "-i", str(src), "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-vn", "-ac", "1", "-ar", "48000",
                      "-c:a", "pcm_s16le", str(out)], "cut the voice")
    return out


def record_voice(copy, project, mk: Path, take=None, clips=None) -> dict:
    """The team's voice: one take, split at its silences, or one clip for each line (`L1.*`, `L2.*`...). Each moment's
    seconds become its clip's length + `LEAD` + `TAIL`. Returns `{line id: seconds of its clip}`."""
    if bool(take) == bool(clips):
        # stand-in words (picks page)
        raise MakeError("give the voice as one take (--take FILE) or one clip for each line (--clips FOLDER)")
    script, moments = _need_moments(project)
    voice_dir = mk / "voice"
    shutil.rmtree(voice_dir, ignore_errors=True)
    voice_dir.mkdir(parents=True)
    ids = [x["id"] for x in script["lines"]]
    if take:
        src = Path(take)
        if not src.is_file():
            # stand-in words (picks page)
            raise MakeError(f"there is no recording at {src}")
        files = dict(zip(ids, split_take(src, len(ids), voice_dir)))
    else:
        folder = Path(clips)
        if not folder.is_dir():
            # stand-in words (picks page)
            raise MakeError(f"there is no folder at {folder}")
        files = {}
        for line_id in ids:
            found = sorted(p for p in folder.iterdir() if p.is_file() and p.stem == line_id)
            if len(found) != 1:
                # stand-in words (picks page)
                raise MakeError(f"the clips folder needs one file named {line_id}.* (it has {len(found)})")
            target = voice_dir / f"{line_id}{found[0].suffix}"
            shutil.copyfile(found[0], target)
            files[line_id] = target
    lengths = {line_id: media.duration(p) for line_id, p in files.items()}
    for m in moments["moments"]:
        m["seconds"] = templates.whole_frames(lengths[m["line"]] + LEAD + TAIL)
    save_moments(project, moments)
    data = load_state(mk)
    data["voice"] = {"mode": "one take" if take else "one clip for each line", "script_sha256": script["sha256"], "files": {k: str(v.relative_to(mk)) for k, v in files.items()},
                     "seconds": lengths}
    save_state(mk, data)
    refresh(mk, project)
    return lengths


# ---- step 6: render and assembly ------------------------------------------------------------------

def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _concat_list(path: Path, files: list[Path]) -> None:
    path.write_text("".join("file '" + str(f).replace("'", "'\\''") + "'\n" for f in files), encoding="utf-8")


def _voice_note(project) -> str:
    voice = next((r for r in rules_mod.load_or_starter(project)["rules"] if r["check"] == "code:voice"), None)
    # stand-in words (picks page)
    return "no voice was recorded, so this cut has no human voice" + (f" ({voice['id']}: {voice['words']})" if voice else "")


def render(copy, project, mk: Path, *, claude: str, first_options: bool = False, helpers_on: bool = True,
           minutes: float = helpers.DEFAULT_MINUTES, cap_usd: float = helpers.DEFAULT_CAP_USD) -> dict:
    """Draws every moment, joins them, lays the voice under, writes `cut-<n>.mp4`, `cut-<n>.json` and `cut-<n>.srt`, and
    runs a check on the cut. Refuses an unapproved script and an open choice with no pick (`first_options` takes the first
    option instead). Returns `{cut, json, seconds, voice, voice_note, warnings, check}`."""
    media.tool("ffmpeg")
    media.tool("ffprobe")
    try:
        script, moments = _need_moments(project)
        wanted = []
        choices = [m for m in moments["moments"] if not _chosen(m) and not (first_options and m["options"])]
        if choices:
            # stand-in words (picks page)
            raise NeedsPerson("pick a template for " + ", ".join(m["id"] for m in choices) + " first (the picks page, or "
                              "--first-options to take the first option of each)")
        for m in moments["moments"]:
            name = _chosen(m) or m["options"][0]
            if name not in templates.TEMPLATES or not templates.TEMPLATES[name].fits(m["kind"]):
                # stand-in words (picks page)
                raise MakeError(f"moment {m['id']} uses the template {name!r}, which does not fit a {m['kind']} moment")
            template = templates.TEMPLATES[name]
            if isinstance(template, templates.HtmlTemplate) and len(clips_for(mk, project, m["id"])) < FILM_CLIPS.get(m["kind"], 0):
                # stand-in words (picks page)
                raise NeedsPerson(f"film the screen of {m['id']} first (video film DIR --address-base URL)")
            wanted.append((m, template))
        state = load_state(mk)
        voice = state.get("voice")
        if voice and voice.get("script_sha256") != script["sha256"]:
            # stand-in words (picks page)
            raise MakeError("the script changed after the voice was recorded: record the voice again (video voice DIR)")
        if voice:    # the moments are timed to the clips, whatever `video moments` wrote since
            for m, _ in wanted:
                m["seconds"] = templates.whole_frames(voice["seconds"][m["line"]] + LEAD + TAIL)
        if helpers_on:
            helpers.preflight(claude)
        n = len(list(mk.glob("cut-*.mp4"))) + 1
        work = mk / f"render-{n}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        assets = {"dir": mk, "warnings": []}
        words = {x["id"]: x["words"] for x in script["lines"]}
        if any(t.name == "ending" for _, t in wanted):      # the ending shows the product's name and its one sentence
            try:
                plan = read_plan(copy)
                assets.update(product=plan["idea"]["title"], sentence=plan["idea"]["sentence"] or "")
            except MakeError:
                pass
        pieces, audio, timeline, start = [], [], [], 0.0
        for m, template in wanted:
            piece = work / f"{m['id']}.mp4"
            template.draw({**template_moment(m, words[m["line"]], mk, project), "template": template.name}, m["seconds"], piece, assets)
            pieces.append(piece)
            end = start + templates.frames_for(m["seconds"]) / templates.FPS
            clip = voice["seconds"][m["line"]] if voice else len(words[m["line"]].split()) / WORDS_PER_SECOND
            timeline.append({"moment": m["id"], "line": m["line"], "template": template.name, "start": round(start, 3), "end": round(end, 3),
                             "words": words[m["line"]], "said_from": round(start + LEAD, 3),
                             "said_to": round(min(start + LEAD + clip, end), 3)})
            if voice:
                audio.append(_audio_piece(mk / voice["files"][m["line"]], end - start, work / f"{m['id']}.wav"))
            start = end
        total = start
        out = mk / f"cut-{n}.mp4"
        _concat_list(work / "video.txt", pieces)
        args = ["-y", "-f", "concat", "-safe", "0", "-i", str(work / "video.txt")]
        if voice:
            _concat_list(work / "voice.txt", audio)
            media.run_ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", str(work / "voice.txt"), "-c", "copy", str(work / "voice.wav")],
                             "join the voice")
            args += ["-i", str(work / "voice.wav"), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", VOICE_BITRATE]
        else:
            args += ["-an"]
        media.run_ffmpeg([*args, "-c:v", "libx264", "-crf", VIDEO_CRF, "-pix_fmt", "yuv420p", "-r", str(templates.FPS),
                          "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)], "join the moments")
        srt = mk / f"cut-{n}.srt"
        srt.write_text("\n".join(f"{i}\n{_srt_time(t['said_from'])} --> {_srt_time(t['said_to'])}\n{t['words']}\n"
                                 for i, t in enumerate(timeline, 1)), encoding="utf-8")
        note = None if voice else _voice_note(project)
        info = {"cut": out.name, "seconds": round(total, 3), "voice": bool(voice), "voice_note": note, "warnings": assets["warnings"],
                "moments": timeline, "lines": [{"id": t["line"], "words": t["words"], "start": t["said_from"], "end": t["said_to"]}
                                               for t in timeline]}
        (mk / f"cut-{n}.json").write_text(json.dumps(info, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        report = check_mod.run_check(copy, project, file=out, transcript=srt, limit_seconds=state.get("limit_override"),
                                     helpers=helpers_on, claude=claude, minutes=minutes, cap_usd=cap_usd)
    except NeedsPerson as e:
        set_step(mk, "render", "needs a person", str(e))
        raise
    except (MakeError, media.MediaError, check_mod.CheckError, helpers.HelperError, OSError) as e:
        set_step(mk, "render", "failed", str(e) if not isinstance(e, OSError) else (e.strerror or str(e)))
        raise
    data = load_state(mk)
    data["cuts"].append(out.name)
    data["check"] = report["id"]
    save_state(mk, data)
    # stand-in words (picks page)
    set_step(mk, "render", "done", f"{out.name}, {total:.1f} seconds", cut=out.name, check=report["id"])
    return {**info, "json": f"cut-{n}.json", "path": str(out), "check": report}


def _audio_piece(clip: Path, seconds: float, out: Path) -> Path:
    """A line's clip placed `LEAD` into its moment, padded (or cut) to the moment's length."""
    media.run_ffmpeg(["-y", "-i", str(clip), "-af", f"aresample=48000,aformat=channel_layouts=mono,adelay={int(LEAD * 1000)},apad",
                      "-t", f"{seconds:.3f}", "-c:a", "pcm_s16le", str(out)], "place the voice")
    return out
