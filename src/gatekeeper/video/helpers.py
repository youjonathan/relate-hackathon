"""Helpers for the video check and for team notes (docs/video.md, "The helpers" and "Team notes and new rules").

A helper is one `claude -p` session on the person's own Claude Code login, run the way the research crew's are: this
file imports `crew.py`'s pieces (`tools_argv`, `Call`, `check_claude`, `stop_processes`, `split_budget`, `child_env`
through `Call`) and copies none. A helper gets only Read and Glob inside a folder of its own that holds the pictures and
words it needs, and the prompt on standard input. What a helper returns is checked and dropped, never repaired.
"""

import contextlib
import json
import re
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import codechecks, media, rules as rules_mod, sheets

PROMPTS = Path(__file__).resolve().parent / "prompts"
JUDGED = ("frames", "transcript", "timing")   # the checks a helper judges
SEES_PICTURES = ("frames", "timing")
SEES_WORDS = ("transcript", "timing")
BATCH_SIZE = 6              # rules in one helper's call
MAX_NOTES = 20              # notes from one call that are kept; the rest are dropped
SAYS_MAX = 300
WORDS_MAX = 300
WHY_MAX = 200
MAX_CUT_FRAMES = 80         # frames at cuts that go in a helper's folder
DEFAULT_MINUTES = 10.0
DEFAULT_CAP_USD = 3.0
MAX_TURNS = 40              # a helper reads up to a dozen sheets, and may read them one by one
NO_COST_SHARE = 20          # a call whose result has no cost counts a twentieth of the cap
POLL = 0.2
KEEP_CHECKS = ("frames", "transcript", "timing", "eye")
NOTES_FILE = "notes.toml"
NOTES_HEADER = "# the team's notes on a cut of the demo video (docs/video.md)"


class HelperError(Exception):
    """One plain line."""


# ---- the calls ------------------------------------------------------------------------------------

def render(name: str, **fields) -> str:
    """A prompt file with its first comment dropped (that line is for the builders) and each `{{name}}` filled in."""
    text = (PROMPTS / name).read_text(encoding="utf-8")
    text = re.sub(r"\A<!--.*?-->\s*", "", text, flags=re.DOTALL)
    for key, value in fields.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def preflight(claude: str) -> None:
    """Refuse in one plain line when `claude` is missing or not logged in (the crew's own check, in this feature's words)."""
    from .. import crew
    try:
        crew.check_claude(claude)
    except crew.CrewError as e:
        # stand-in words (picks page): the crew's refusal lines, with "the crew" said as "the video helpers"
        raise HelperError(str(e).replace("the crew", "the video helpers")) from None


def argv_for(claude: str, budget: float | None, model: str | None = None) -> list[str]:
    """`crew.tools_argv` in its Read-only form, widened to Read and Glob and given room for a dozen sheets."""
    from .. import crew
    argv = crew.tools_argv(claude, model=model or crew.DEFAULT_MODEL, session="", resume=False, budget=budget,
                           read_only=True)
    argv[argv.index("--tools") + 1] = "Read,Glob"
    argv[argv.index("--max-turns") + 1] = str(MAX_TURNS)
    return argv + ["Glob"]       # `--allowedTools Read` ends the argument list


def notes_object(text) -> dict | None:
    """The last JSON object in `text` that has a `notes` list (the whole text first)."""
    text = str(text or "").strip()
    with contextlib.suppress(ValueError):
        obj = json.loads(text)
        if isinstance(obj, dict) and isinstance(obj.get("notes"), list):
            return obj
    found, decoder = None, json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        with contextlib.suppress(ValueError):
            obj, _ = decoder.raw_decode(text, m.start())
            if isinstance(obj, dict) and isinstance(obj.get("notes"), list):
                found = obj
    return found


def object_with(text, key: str) -> dict | None:
    """The last JSON object in `text` that has the key `key`."""
    found, decoder = None, json.JSONDecoder()
    for m in re.finditer(r"\{", str(text or "")):
        with contextlib.suppress(ValueError):
            obj, _ = decoder.raw_decode(text, m.start())
            if isinstance(obj, dict) and key in obj:
                found = obj
    return found


def valid_note(n, ids: set, seconds: float, folder: Path) -> dict | None:
    """A helper's note as a report note, or None (it is dropped, never repaired)."""
    if not isinstance(n, dict):
        return None
    at, says, frame = n.get("at"), n.get("says"), n.get("frame")
    if n.get("rule") not in ids:
        return None
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at <= seconds:
        return None
    if not isinstance(says, str) or not 1 <= len(says.strip()) <= SAYS_MAX:
        return None
    if not isinstance(frame, str) or not frame or frame != Path(frame).name or not (folder / frame).is_file():
        return None
    return {"at": round(float(at), 2), "rule": n["rule"], "says": says.strip(), "frame": frame, "by": "helper"}


def run_calls(calls, shares, minutes: float, cap_usd: float):
    """Start every call, wait for them side by side, and stop what is left by process id at the time box or the cap.
    Returns `(stopped_by or "", cost)`; a stopped call counts its whole share, a result with no cost a twentieth of the cap."""
    from .. import crew
    for c in calls:
        c.start()
    end = time.monotonic() + minutes * 60
    stopped_by = ""
    while True:
        running = [c for c in calls if not c.finished()]
        if not running:
            break
        done_cost = sum(cap_usd / NO_COST_SHARE if c.cost() is None else c.cost() for c in calls if c.finished())
        if time.monotonic() >= end:
            stopped_by = "stopped by time box"
        elif done_cost >= cap_usd:
            stopped_by = "usage cap"
        if stopped_by:
            crew.stop_processes([c.proc for c in running])
            break
        time.sleep(POLL)
    for c in calls:
        if c.thread:
            c.thread.join(timeout=10)
    cost = 0.0
    for c, share in zip(calls, shares):
        got = c.cost()
        if got is not None:
            cost += got
        elif stopped_by and c.result is None:
            cost += share
        else:
            cost += cap_usd / NO_COST_SHARE
    return stopped_by, cost


def _transcript_text(segments) -> str:
    return "\n".join((f"[{codechecks.mmss(s['start'])}] " if s["start"] is not None else "") + s["text"] for s in segments) + "\n"


def judge(folder: Path, path, rules: list[dict], seconds: float, cuts: list, frames: dict, segments, *, claude: str,
          minutes: float = DEFAULT_MINUTES, cap_usd: float = DEFAULT_CAP_USD) -> dict:
    """Helpers judge the `on` rules whose check is `frames`, `transcript` or `timing`. `folder` is the check's folder
    (it holds `frames/`; `sheets/` and `helpers/` are made here), `path` the video in it. Returns `{"notes", "helpers", "dropped", "skipped"}`."""
    from .. import crew
    asked, skipped = [], {}
    for r in rules:
        if not r["on"] or r["check"] not in JUDGED:
            continue
        if r["check"] == "transcript" and not segments:
            # stand-in words (picks page)
            skipped[r["id"]] = "no transcript was given (--transcript FILE)"
            continue
        asked.append(r)
    state = {"state": "done", "calls": 0, "cost": 0.0, "dropped": 0, "failed": 0}
    if not asked:
        return {"notes": [], "helpers": state, "dropped": 0, "skipped": skipped}
    batches = [asked[i:i + BATCH_SIZE] for i in range(0, len(asked), BATCH_SIZE)]
    share = crew.split_budget(cap_usd, len(batches))
    if share == 0.0:
        return {"notes": [], "helpers": {**state, "state": "usage cap"}, "dropped": 0, "skipped": skipped}
    pictures = []
    if any(r["check"] in SEES_PICTURES for r in asked):
        sheet_dir = folder / "sheets"
        names = sheets.make_sheets(path, sheet_dir, seconds)
        pictures = [sheet_dir / n for n in names]
        pictures += [folder / "frames" / frames[c] for c in cuts if c in frames][:MAX_CUT_FRAMES]
    calls, made = [], []
    for n, batch in enumerate(batches, 1):
        where = folder / "helpers" / str(n)
        where.mkdir(parents=True, exist_ok=True)
        files = []
        if any(r["check"] in SEES_PICTURES for r in batch):
            for p in pictures:
                sheets.link_or_copy(p, where / p.name)
                files.append(p.name)
        if segments and any(r["check"] in SEES_WORDS for r in batch):
            (where / "transcript.txt").write_text(_transcript_text(segments), encoding="utf-8")
            files.append("transcript.txt")
        lines = [f"- {r['id']} ({r['check']}): {r['words']}. Why it matters: {r['why']}" for r in batch]
        prompt = render("judge.md", batch=n, seconds=round(seconds, 1), files="\n".join(f"- {f}" for f in files) or "- (none)",
                        rules="\n".join(lines))
        argv = argv_for(claude, share)
        calls.append(crew.Call(argv, prompt, where, folder / "helpers" / f"{n}.jsonl", folder / "helpers" / f"{n}.log"))
        made.append((batch, where))
    stopped_by, cost = run_calls(calls, [share] * len(calls), minutes, cap_usd)
    notes, dropped, failed = [], 0, 0
    for call, (batch, where) in zip(calls, made):
        if call.result is None or call.proc.returncode != 0 or (call.result or {}).get("is_error"):
            failed += 1
            continue
        obj = notes_object(call.text())
        if obj is None:
            failed += 1
            continue
        ids = {r["id"] for r in batch}
        kept = 0
        for n in obj["notes"]:
            good = valid_note(n, ids, seconds, where) if kept < MAX_NOTES else None
            if good is None:
                dropped += 1
            else:
                notes.append(good)
                kept += 1
    final = stopped_by or ("failed" if failed == len(calls) else "done")
    return {"notes": notes, "dropped": dropped, "skipped": skipped,
            "helpers": {"state": final, "calls": len(calls), "cost": round(cost, 4), "dropped": dropped, "failed": failed}}


# ---- the team's notes -----------------------------------------------------------------------------

def notes_path(project) -> Path:
    return Path(project) / rules_mod.FOLDER / NOTES_FILE


def load_notes(project) -> dict:
    """`{"note_next": N, "notes": [...]}` from `demo-video/notes.toml` (empty when there is none)."""
    path = notes_path(project)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"note_next": 1, "notes": []}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        # stand-in words (picks page)
        raise HelperError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    notes = data.get("note", [])
    nxt = data.get("note_next", 1)
    if not isinstance(notes, list) or isinstance(nxt, bool) or not isinstance(nxt, int) or not all(
            isinstance(n, dict) and isinstance(n.get("id"), str) for n in notes):
        # stand-in words (picks page)
        raise HelperError(f"{path} is not a notes file")
    return {"note_next": nxt, "notes": notes}


_s = rules_mod._s


def dumps_notes(data: dict) -> str:
    out = [NOTES_HEADER, "", f"note_next = {int(data['note_next'])}"]
    for n in data["notes"]:
        out += ["", "[[note]]", f"id = {_s(n['id'])}", f"at = {float(n['at'])!r}", f"words = {_s(n['words'])}",
                f"by = {_s(n.get('by', ''))}", f"when = {_s(n.get('when', ''))}"]
        if n.get("check"):
            out.append(f"check = {_s(n['check'])}")
        if "kept" in n:
            out.append(f"kept = {'true' if n['kept'] else 'false'}")
        if n.get("rule"):
            out.append(f"rule = {_s(n['rule'])}")
        p = n.get("proposed")
        if p:
            out += ["", "[note.proposed]", f"keep = {'true' if p['keep'] else 'false'}", f"words = {_s(p.get('words', ''))}",
                    f"why = {_s(p.get('why', ''))}", f"check = {_s(p.get('check', ''))}"]
    return "\n".join(out) + "\n"


def save_notes(project, data: dict) -> None:
    import os
    path = notes_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(dumps_notes(data), encoding="utf-8")
    os.replace(tmp, path)


def parse_at(text: str) -> float:
    """Seconds from `0:41`, `1:02:03` or plain seconds."""
    text = str(text).strip()
    m = re.fullmatch(r"(?:(\d+):)?(\d+):([0-5]\d)", text)
    if m:
        return int(m.group(1) or 0) * 3600.0 + int(m.group(2)) * 60 + int(m.group(3))
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    # stand-in words (picks page)
    raise HelperError(f"cannot read the time {text!r}: write it as M:SS, such as 0:41")


def add_note(project, at: float, words: str, by: str, check_id: str | None = None) -> dict:
    """Append a note; its id (`N1`, ...) is never used twice, a dropped or kept note's number included."""
    words = " ".join(str(words).split())
    if not words:
        # stand-in words (picks page)
        raise HelperError("the note has no words")
    data = load_notes(project)
    note = {"id": f"N{data['note_next']}", "at": float(at), "words": words, "by": by,
            "when": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if check_id:
        note["check"] = check_id
    data["note_next"] += 1
    data["notes"].append(note)
    save_notes(project, data)
    return note


def find_note(data: dict, note_id: str) -> dict:
    for n in data["notes"]:
        if n["id"] == note_id:
            return n
    # stand-in words (picks page)
    raise HelperError(f"there is no note {note_id} in {rules_mod.FOLDER}/{NOTES_FILE}")


def valid_proposal(obj) -> dict | None:
    """The reviewer's answer as `{keep, words, why, check}`, or None when it breaks a limit (dropped, never repaired)."""
    if not isinstance(obj, dict) or not isinstance(obj.get("keep"), bool):
        return None
    words, why, check = obj.get("words", ""), obj.get("why", ""), obj.get("check", "")
    if not all(isinstance(x, str) for x in (words, why, check)):
        return None
    words, why = " ".join(words.split()), " ".join(why.split())
    if obj["keep"]:
        if not 1 <= len(words) <= WORDS_MAX or not 1 <= len(why) <= WHY_MAX or check not in KEEP_CHECKS:
            return None
    elif len(words) > WORDS_MAX or len(why) > WHY_MAX or (check and check not in KEEP_CHECKS):
        return None
    return {"keep": obj["keep"], "words": words, "why": why, "check": check}


def propose(copy, project, note: dict, *, claude: str, minutes: float = DEFAULT_MINUTES,
            cap_usd: float = DEFAULT_CAP_USD) -> dict | None:
    """One reviewer call on a note. Saves `proposed` on the note and returns it; None when the answer was not usable."""
    from .. import crew
    from . import check
    data = rules_mod.load_or_starter(project)
    where = check.home(copy) / "video" / "notes" / f"{note['id']}-{check.new_id()}"
    where.mkdir(parents=True, exist_ok=True)
    (where / "note.txt").write_text(f"{codechecks.mmss(note['at'])}  {note['words']}\n", encoding="utf-8")
    (where / "rules.txt").write_text("\n".join(f"{r['id']} ({r['check']}): {r['words']}" for r in data["rules"]) + "\n",
                                     encoding="utf-8")
    prompt = render("keep.md", note_line=f"Note: {note['words']}", at=codechecks.mmss(note["at"]))
    call = crew.Call(argv_for(claude, crew.split_budget(cap_usd, 1)), prompt, where, where.parent / f"{where.name}.jsonl",
                     where.parent / f"{where.name}.log")
    run_calls([call], [cap_usd], minutes, cap_usd)
    proposal = None
    if call.result is not None and call.proc.returncode == 0 and not call.result.get("is_error"):
        proposal = valid_proposal(object_with(call.text(), "keep"))
    if proposal is None:
        return None
    full = load_notes(project)
    find_note(full, note["id"])["proposed"] = proposal
    save_notes(project, full)
    return proposal


def keep(project, note_id: str, yes: bool, words: str | None = None) -> str:
    """The person's answer to "keep this as a rule?": `yes` adds a team rule from the note and returns its id; `no`
    marks the note `kept = false` and returns ''."""
    data = load_notes(project)
    note = find_note(data, note_id)
    if "kept" in note:
        # stand-in words (picks page)
        raise HelperError(f"note {note_id} was already answered ({'kept as ' + note['rule'] if note['kept'] else 'not kept'})")
    if not yes:
        note["kept"] = False
        save_notes(project, data)
        return ""
    proposed = note.get("proposed") or {}
    text = words if words is not None else (proposed.get("words") if proposed.get("keep") else None)
    if not text or not str(text).strip():
        # stand-in words (picks page)
        raise HelperError(f"note {note_id} has no proposed rule words: give them with --words")
    check = proposed.get("check") if proposed.get("keep") and proposed.get("check") in KEEP_CHECKS else "frames"
    # stand-in words (picks page): the rule's why when the helper gave none
    why = (proposed.get("why") if proposed.get("keep") else "") or f"the team asked for it in note {note_id}"
    if not rules_mod.rules_path(project).is_file():
        rules_mod.init(project)
    rid = rules_mod.add(project, text, why, check, "any team", source=f"team note {note_id}",
                        quotes=[{"text": note["words"], "said_by": note.get("by", ""), "at": codechecks.mmss(note["at"])}])
    data = load_notes(project)
    note = find_note(data, note_id)
    note["kept"], note["rule"] = True, rid
    save_notes(project, data)
    return rid
