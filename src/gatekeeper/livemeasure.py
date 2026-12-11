"""The live frame's part overlay measure (docs/product-live.md, "The routes and the part overlay", "The measure"): where each top-level part of a version sits
on the team's running web page. A headless browser (`liveshot.py`, a standalone script run under a Python that has Playwright,
the way `pincapture.py` runs `pinshot.py`) opens the page at the frame's size, saves a picture and lists the visible elements.
A part's exact box is the first element a quoted phrase of one of its demo steps names; the parts left go to the assistant once,
with words and boxes only (never the picture, never anything typed); what is still left is not placed. The result is two files
in `productlive.state_dir(copy)`, on this laptop only: `picture.png` and `measure.json` (docs/product-live.md, "The measure").

`measure` is synchronous and takes the shot runner and the assistant as parameters, so tests drive it with fakes; `Measurer`
runs one at a time on a thread."""

import json
import math
import os
import re
import secrets
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import assistant, claudecode, productlive

SHOT = Path(__file__).resolve().parent / "liveshot.py"
LIMIT = 60                 # seconds the browser may take
ELEMENTS_MAX = 300         # elements kept, and listed to the assistant
PARTS_MAX = 60             # parts listed to the assistant
TEXT_MAX = 200             # characters of an element's words kept
NOTE_MAX = 300             # characters of a part's note listed to the assistant
PICTURE_MAX = 20_000_000   # bytes of a picture file
BY = ("step", "assistant")
NO_PICTURE = "the browser saved no picture"   # stand-in words (picks page)
BAD_ELEMENTS = "the browser listed nothing the measure can read"   # stand-in words (picks page)
GENERIC = "the page could not be measured"   # stand-in words (picks page)

PLACE_SYSTEM = (  # the assistant's task; the words never reach a person
    "You place parts of a product on its running web page. You are given the parts (an id, a title and a note) and a numbered "
    "list of the visible elements of the page's opening screen, each with its role, its words and its box in CSS pixels "
    "(x, y, width, height). For each part, answer the number of the one element that shows that part, or 0 when no element "
    "shows it. Answer only about the parts listed; give each part at most once. Use only what the list says.")
PLACE_SHAPE = {"type": "object", "additionalProperties": False, "required": ["placements"],
               "properties": {"placements": {"type": "array", "items": {
                   "type": "object", "additionalProperties": False, "required": ["part", "element"],
                   "properties": {"part": {"type": "string"}, "element": {"type": "integer"}}}}}}
PLACE_MAX_TOKENS = 2000

# A double or curly quote pairs with the next one of its kind (an empty pair `""` is consumed, so it can never pair with a later
# quote); a single quote only opens after a space or the start and only closes before a space, punctuation or the end, so an
# apostrophe inside a word ("it's", "don't") never counts.
_QUOTED = re.compile(r'"([^"]*)"|“([^”]*)”|(?<!\S)\'([^\']*)\'(?=\s|[.,;:!?)\]]|$)')


class MeasureError(Exception):
    """One plain line."""


# ---- the files ---------------------------------------------------------------------------------

def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_atomic(path: Path, data: bytes) -> None:
    """The whole file to a temporary name in the same folder, then renamed over: never a half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def read_measure(state_dir) -> dict | None:
    """`measure.json` as written, or None when it is missing or not in the form this file writes."""
    try:
        found = json.loads((Path(state_dir) / "measure.json").read_text(encoding="utf-8"))
        size = found["size"]
        ok = (found["state"] in ("done", "failed") and isinstance(found["version"], str) and isinstance(found["frame"], str)
              and isinstance(found["at"], str) and isinstance(size["w"], int) and isinstance(size["h"], int)
              and isinstance(found["regions"], list) and isinstance(found["not_placed"], list))
        if not ok:
            return None
        for r in found["regions"]:
            if r["by"] not in BY or not isinstance(r["part"], str) or not all(isinstance(r[k], (int, float)) for k in "xywh"):
                return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found


def picture_size_of(png: bytes) -> tuple[int, int] | None:
    """Width and height from a PNG's header, or None for bytes that are not one."""
    if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        return None
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def picture_size(path) -> tuple[int, int] | None:
    """The same for a file."""
    try:
        with open(path, "rb") as f:
            return picture_size_of(f.read(24))
    except OSError:
        return None


# ---- the browser -------------------------------------------------------------------------------

def clean_elements(raw, size: tuple[int, int]) -> list[dict]:
    """The elements the browser listed, checked and clipped to the viewport again here (the script's answer is not trusted)."""
    if not isinstance(raw, list):
        raise MeasureError(BAD_ELEMENTS)
    width, height = size
    out = []
    for e in raw:
        if not isinstance(e, dict):
            continue
        try:
            box = [float(e[k]) for k in ("x", "y", "w", "h")]
        except (KeyError, TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in box):
            continue
        x0, y0 = max(0.0, box[0]), max(0.0, box[1])
        x1, y1 = min(float(width), box[0] + box[2]), min(float(height), box[1] + box[3])
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            continue
        words = {k: re.sub(r"\s+", " ", e[k]).strip()[:TEXT_MAX] if isinstance(e.get(k), str) else "" for k in ("text", "role", "name")}
        if not words["text"] and not words["name"]:
            continue
        out.append({**words, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0})
        if len(out) >= ELEMENTS_MAX:
            break
    return out


def run_shot(address: str, size: tuple[int, int], out_dir) -> list[dict]:
    """Run `liveshot.py` under a Python that has Playwright; `out_dir/shot.png` is the picture, the answer the elements."""
    from .video import templates
    out_dir = Path(out_dir)
    templates.run_script(SHOT, ["--address", address, "--size", f"{size[0]}x{size[1]}", "--out", str(out_dir)], LIMIT,
                         "measure the live page")
    try:
        raw = json.loads((out_dir / "elements.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise MeasureError(BAD_ELEMENTS) from None
    return clean_elements(raw, size)


# ---- the exact boxes ---------------------------------------------------------------------------

def quoted(title: str) -> list[str]:
    """Every quoted phrase of a step's words (straight double, curly double or single quotes), in order."""
    return [next(g for g in m.groups() if g is not None).strip() for m in _QUOTED.finditer(title or "")
            if any(g is not None and g.strip() for g in m.groups())]


def find_element(elements: list[dict], phrase: str) -> dict | None:
    """The first element whose words or name are the phrase exactly, else the first that match it in any capitals."""
    for e in elements:
        if phrase in (e["text"], e["name"]):
            return e
    low = phrase.casefold()
    for e in elements:
        if low in (e["text"].casefold(), e["name"].casefold()):
            return e
    return None


def place_by_steps(part_ids: list[str], steps: list[dict], elements: list[dict]) -> dict[str, dict]:
    """`{part id: element}` for each part one of whose demo steps quotes a phrase the page shows. `steps` are
    `{"id", "text", "parts": [part ids]}`; the first step (in the order given), then its first phrase, that matches wins."""
    placed: dict[str, dict] = {}
    for part in part_ids:
        for step in steps:
            if part not in step["parts"]:
                continue
            for phrase in quoted(step["text"]):
                found = find_element(elements, phrase)
                if found is not None:
                    placed[part] = found
                    break
            if part in placed:
                break
    return placed


# ---- the assistant -----------------------------------------------------------------------------

def assistant_ready() -> bool:
    """Whether there is an assistant to ask: the person's key, else their Claude Code (never the relay)."""
    return bool(assistant._key() or claudecode.enabled())


def ask_assistant(request: dict):
    return assistant._anthropic_answer(request)


def place_request(parts: list[dict], elements: list[dict]) -> dict:
    """The request: the part titles and notes and the numbered elements, words and boxes only."""
    listed = [{"id": p["id"], "title": p["title"], "note": (p.get("description") or "")[:NOTE_MAX]} for p in parts[:PARTS_MAX]]
    lines = [f"{i}. [{e['role'] or 'element'}] {e['text'] or e['name']}"
             + (f" (name: {e['name']})" if e["name"] and e["text"] and e["name"] != e["text"] else "")
             + f" box {round(e['x'])},{round(e['y'])},{round(e['w'])},{round(e['h'])}" for i, e in enumerate(elements, 1)]
    message = (f"The parts, as JSON:\n{json.dumps(listed, ensure_ascii=False, indent=2)}\n\n"
               f"The elements of the page's opening screen:\n" + "\n".join(lines))
    return {"model": assistant.CONTRACT["model"], "max_tokens": PLACE_MAX_TOKENS, "system": PLACE_SYSTEM,
            "messages": [{"role": "user", "content": message}],
            "output_config": {"format": {"type": "json_schema", "schema": PLACE_SHAPE}}}


def check_placements(raw, part_ids, count: int) -> dict[str, int]:
    """`{part id: element number 1..count}` from the assistant's answer; raises `MeasureError` for anything that does not fit
    (a part that is not in the version, a number out of range or not a whole number, a part twice, any other shape): the
    whole answer is then refused. An element 0 means "none"."""
    if not isinstance(raw, dict) or set(raw) != {"placements"} or not isinstance(raw["placements"], list):
        raise MeasureError("the assistant's answer was not a list of placements")  # stand-in words (picks page)
    out: dict[str, int] = {}
    for item in raw["placements"]:
        if not isinstance(item, dict) or set(item) != {"part", "element"}:
            raise MeasureError("a placement did not have a part and an element")  # stand-in words (picks page)
        part, number = item["part"], item["element"]
        if not isinstance(part, str) or part not in part_ids:
            raise MeasureError("a placement named a part that is not in the version")  # stand-in words (picks page)
        if isinstance(number, bool) or not isinstance(number, int) or not 0 <= number <= count:
            raise MeasureError("a placement named an element that is not on the page")  # stand-in words (picks page)
        if part in out:
            raise MeasureError("a part was placed twice")  # stand-in words (picks page)
        out[part] = number
    return {p: n for p, n in out.items() if n}


def place_by_assistant(parts: list[dict], all_ids, elements: list[dict], ask, ready) -> dict[str, dict]:
    """`{part id: element}` the assistant placed, `{}` when there is no assistant, nothing left to place, or its answer was
    refused (whole) or could not be had."""
    if not parts or not elements or not ready():
        return {}
    try:
        got = check_placements(ask(place_request(parts, elements)), set(all_ids), len(elements))
    except Exception as e:   # a refused or failed answer places nothing; the exact boxes stay
        if not isinstance(e, (MeasureError, assistant.SuggestionError)):
            print(f"live measure assistant failed: {type(e).__name__}", flush=True)
        return {}
    wanted = {p["id"] for p in parts}
    return {p: elements[n - 1] for p, n in got.items() if p in wanted}


# ---- the measure -------------------------------------------------------------------------------

def _fractions(e: dict, size: tuple[int, int]) -> dict:
    w, h = size
    return {"x": round(e["x"] / w, 4), "y": round(e["y"] / h, 4), "w": round(e["w"] / w, 4), "h": round(e["h"] / h, 4)}


def _first_line(e: Exception) -> str:
    """The first line of an error this file or its helpers raise on purpose; any other error is the generic line."""
    from .video import media
    text = str(e).strip().splitlines()[0][:300] if str(e).strip() else ""
    return text if text and isinstance(e, (MeasureError, assistant.SuggestionError, media.MediaError)) else GENERIC


def measure(state_dir, job: dict, shot=run_shot, ask=ask_assistant, ready=assistant_ready, now=_utc_now) -> dict:
    """One measure of one running page, written to `state_dir`: `picture.png` first, then `measure.json`. `job` is
    `{"version", "frame", "address", "size": (w, h), "parts": [{"id","title","description"}] (top-level, in plan order),
    "steps": [{"id","text","parts"}]}`. A failure writes `measure.json` with state `failed` and its reason, leaving the last
    picture as it was. Returns what was written."""
    state_dir = Path(state_dir)
    size = (int(job["size"][0]), int(job["size"][1]))
    base = {"version": job["version"], "frame": job["frame"], "size": {"w": size[0], "h": size[1]}}
    try:
        with tempfile.TemporaryDirectory(prefix="live-measure-") as tmp:
            elements = shot(job["address"], size, Path(tmp))
            try:
                png = (Path(tmp) / "shot.png").read_bytes()
            except OSError:
                raise MeasureError(NO_PICTURE) from None
        if not png or len(png) > PICTURE_MAX or picture_size_of(png) is None:
            raise MeasureError(NO_PICTURE)
        elements = clean_elements(elements, size)
        ids = [p["id"] for p in job["parts"]]
        exact = place_by_steps(ids, job["steps"], elements)
        left = [p for p in job["parts"] if p["id"] not in exact]
        guessed = place_by_assistant(left, ids, elements, ask, ready)
        regions = [{"part": p, **_fractions(exact[p], size), "by": "step"} for p in ids if p in exact]
        regions += [{"part": p, **_fractions(guessed[p], size), "by": "assistant"} for p in ids if p in guessed]
        record = {"at": now(), **base, "regions": regions, "not_placed": [p for p in ids if p not in exact and p not in guessed],
                  "state": "done", "error": ""}
        write_atomic(state_dir / "picture.png", png)
    except Exception as e:
        record = {"at": now(), **base, "regions": [], "not_placed": [], "state": "failed", "error": _first_line(e)}
    write_atomic(state_dir / "measure.json", (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    return record


class Measurer:
    """At most one measure at a time for one copy, on a thread. `start` answers at once."""

    def __init__(self, state_dir):
        self.state_dir = Path(state_dir)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self, job: dict, **fakes) -> bool:
        """Start a measure; False (and nothing started) when one is running already. `fakes` are `measure`'s `shot`, `ask`,
        `ready` and `now` (tests)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._thread = threading.Thread(target=measure, args=(self.state_dir, job), kwargs=fakes, daemon=True,
                                            name="live measure")
            self._thread.start()
            return True

    def join(self, timeout: float = 30.0) -> None:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
