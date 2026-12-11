"""The assistant's drawing of the product (docs/product-drawing.md, "Who draws, and when"): when a version is signed, the laptop
of the person who signed it asks the assistant (a key, else that person's Claude Code, never the relay) for a block tree and the
frame it sits in, checks it with `productdrawing.validate_tree`, keeps it with `store_tree` and records it with
`productdrawing.record_drawing`. At most one background run for each version; its state is kept at
`<copy>/drawings/runs/<version>.json`. The request is the `product_drawing` entry of `assistant_contract.json`."""

import copy as _copy
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import assistant, productdrawing
from .productdrawing import ALL_FRAMES, BLOCKS, FRAME_BLOCKS, ProductDrawingError

DRAW = assistant.CONTRACT["product_drawing"]
RUNS_DIR = "runs"            # `<copy>/drawings/runs/<version>.json`
STALE_AFTER = 600            # seconds a `running` state may stand before it counts as refused
STATES = ("none", "running", "refused", "done")
STALE_REASON = "the run did not finish in time"  # stand-in words (picks page)
NO_ANSWER_SHAPE = "the answer was not a frame and a tree"  # stand-in words (picks page)
NO_FRAME = "the answer named a frame that is not one of the frames"  # stand-in words (picks page)
GENERIC = "something went wrong while drawing"  # stand-in words (picks page)

# the words that pick a frame (see `pick_frame`): the first group with a hit wins, in this order
FRAME_WORDS = (
    ("phone", ("iphone", "android", "ios app", "mobile app", "phone app", "smartphone", "mobile", "phone")),
    ("browser", ("website", "web app", "web page", "webpage", "web site", "browser", "web-based", "online")),
    ("desktop", ("mac app", "macos", "windows app", "desktop", "menu bar", "menubar", "laptop app")),
    ("terminal", ("command-line", "command line", "cli", "terminal", "shell script", "console")),
)
_FRAME_RES = tuple((frame, re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b", re.I))
                   for frame, words in FRAME_WORDS)

_lock = threading.Lock()
_threads: dict[tuple[str, str], threading.Thread] = {}   # the running background runs (tests join them)


# ---- the frame ---------------------------------------------------------------------------------

def pick_frame(statement, parts) -> str:
    """The frame the assistant is asked to start from, by words alone and no model: `phone` for a phone, iPhone, Android or
    mobile app, `browser` for a website or web app, `desktop` for a Mac, Windows or desktop app, `terminal` for a
    command-line tool, else `diagram` (a library, an API, hardware, a service: nothing with a screen). The statement is read
    first; only when it says nothing do the parts' titles and descriptions decide."""
    texts = [statement if isinstance(statement, str) else ""]
    texts.append(" ".join(f"{p.get('title') or p.get('name') or ''} {p.get('description') or ''}" for p in (parts or [])
                          if isinstance(p, dict)))
    for text in texts:
        for frame, pattern in _FRAME_RES:
            if pattern.search(text):
                return frame
    return "diagram"


# ---- the state of a run ------------------------------------------------------------------------

def _state_file(copy, version_id) -> Path:
    return Path(copy) / productdrawing.DIR_NAME / RUNS_DIR / f"{version_id}.json"


def _write_state(copy, version_id, state: str, reason: str = "") -> None:
    path = _state_file(copy, version_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(json.dumps({"state": state, "at": time.time(), "reason": reason}) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _claim(copy, version_id) -> bool:
    """Create the run's state file as `running`, only if no file is there yet (an exclusive create, so of two processes
    asking at once one wins). False when another already holds it."""
    path = _state_file(copy, version_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps({"state": "running", "at": time.time(), "reason": ""}) + "\n")
    return True


def _read_state(copy, version_id) -> dict | None:
    try:
        found = json.loads(_state_file(copy, version_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or found.get("state") not in STATES[1:]:
        return None
    if found["state"] == "running" and not (_alive(copy, version_id)
                                            or time.time() - float(found.get("at") or 0) < STALE_AFTER):
        return {**found, "state": "refused", "reason": STALE_REASON}
    return found


def _alive(copy, version_id) -> bool:
    t = _threads.get((str(copy), version_id))
    return t is not None and t.is_alive()


def status(copy, version_id) -> dict:
    """`{"state": "none|running|refused|done"}` for the version's drawing run on this laptop. A `running` older than ten
    minutes, with no run alive in this process, reads `refused`."""
    found = _read_state(copy, version_id)
    return {"state": found["state"] if found else "none"}


# ---- what the assistant is told ----------------------------------------------------------------

def _fill(template: str, values: dict) -> str:
    """The template with each `{{name}}` of `values` filled in one pass, so a value that holds `{{x}}` stays as it is."""
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)] if m.group(1) in values else m.group(0), template)


def _system() -> str:
    caps = (f"each text and each item at most {productdrawing.TEXT_MAX} characters, at most {productdrawing.ITEMS_MAX} items in "
            f"a block, at most {productdrawing.DEPTH_MAX} levels of children (the top block is level 1), at most "
            f"{productdrawing.BLOCKS_MAX} blocks in all")
    frames = "; ".join(f"{frame}: {', '.join(types)}" for frame, types in FRAME_BLOCKS.items())
    return _fill(DRAW["system"], {"blocks": ", ".join(BLOCKS), "frames": ", ".join(ALL_FRAMES), "frame_blocks": frames,
                                  "caps": caps, "text_max": str(productdrawing.TEXT_MAX)})


def _compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def request_body(state: dict, frame: str, earlier: dict | None = None) -> dict:
    """The request for one version's drawing. `state` is `{"statement", "parts": [{"id","title","description","parent"}]}`;
    `earlier`, when an earlier drawn version exists, is `{"tree", "frame", "changed", "new", "dropped"}` (lists of part ids)."""
    kept = ""
    if earlier is not None:
        kept = _fill(DRAW["earlier_template"], {
            "frame": earlier["frame"], "tree": _compact(earlier["tree"]), "changed": ", ".join(earlier["changed"]) or "none",
            "new": ", ".join(earlier["new"]) or "none", "dropped": ", ".join(earlier["dropped"]) or "none"})
    message = _fill(DRAW["user_template"], {
        "statement": state["statement"], "parts": json.dumps(state["parts"][:DRAW["parts_max"]], ensure_ascii=False, indent=2),
        "frame": frame, "earlier": kept})
    return {"model": assistant.CONTRACT["model"], "max_tokens": DRAW["max_tokens"], "system": _system(),
            "messages": [{"role": "user", "content": message}],
            "output_config": {"format": {"type": "json_schema", "schema": DRAW["answer_shape"]}}}


# ---- what the graph holds ----------------------------------------------------------------------

DRAWINGS = ("MATCH (d:ProductDrawing)-[:DRAWS]->(v:Version) RETURN v.id AS version, d.id AS id, d.at AS at, d.source AS source, "
            "d.frame AS frame, d.hash AS hash, d.ext AS ext ORDER BY at, id")


def _drawings(data) -> list[dict]:
    try:
        return data._rows(DRAWINGS)
    except Exception:   # a copy whose kinds have no ProductDrawing yet holds none
        return []


def _parts_of(versions: dict, conn, version_id: str) -> list[dict]:
    """The IN IT parts live under one version (not the underneath parts, `productdrawing.is_underneath`, nor what is inside
    them), `{"id","title","description","parent"}` (`parent` None for a main part), with the
    description from the version's own notes, else from the newest version it replaced."""
    from . import sorting
    chain, seen, queue = [], set(), [version_id]
    while queue:
        vid = queue.pop(0)
        if vid in seen or vid not in versions:
            continue
        seen.add(vid)
        chain.append(versions[vid])
        queue += sorted(versions[vid]["replaces"])
    notes: dict[str, str] = {}
    for c in chain:
        for n in c["part_notes"]:
            notes.setdefault(n["part"], n["text"])
    live = sorting.live_under(conn, version_id)[0]
    under = {cid for cid, f in live.items() if f["parent"] == version_id and productdrawing.is_underneath(f["title"])}
    while True:   # an underneath part (the project's setup) has no spot, and nothing inside it is drawn
        more = {cid for cid, f in live.items() if f["parent"] in under and cid not in under}
        if not more:
            break
        under |= more
    parts = [{"id": cid, "title": f["title"], "description": notes.get(cid, ""),
              "parent": None if f["parent"] == version_id else f["parent"]} for cid, f in live.items() if cid not in under]
    parts.sort(key=lambda p: (p["parent"] is not None, p["id"]))
    return parts


def _replaced(versions: dict, version_id: str) -> list[str]:
    """The versions the version replaced, nearest first."""
    out, seen, queue = [], {version_id}, sorted(versions[version_id]["replaces"])
    while queue:
        vid = queue.pop(0)
        if vid in seen or vid not in versions:
            continue
        seen.add(vid)
        out.append(vid)
        queue += sorted(versions[vid]["replaces"])
    return out


def _signature(parts: list[dict]) -> dict[str, tuple]:
    """For each main part, what a redraw depends on: its own title and description and those of every part inside it."""
    kids: dict[str, list[dict]] = {}
    for p in parts:
        kids.setdefault(p["parent"], []).append(p)

    def walk(p):
        return (p["id"], p["title"], p["description"], tuple(sorted(walk(k) for k in kids.get(p["id"], []))))
    return {p["id"]: walk(p) for p in parts if p["parent"] is None}


def _gather(data, copy, version_id: str) -> dict:
    """Everything the request needs for the version: its statement and parts and, when an earlier drawn version exists, the
    earlier tree with which parts changed, are new or were dropped."""
    drawings = _drawings(data)

    def read():
        versions = {v["id"]: v for v in data._versions()}
        v = versions[version_id]
        parts = _parts_of(versions, data.conn, version_id)
        statement = v["product"] or v["sentence"] or ""
        if v["idea"]:
            statement = f"{v['idea']}. {statement}".strip()
        earlier = None
        for vid in _replaced(versions, version_id):
            rows = [d for d in drawings if d["version"] == vid and d["source"] == "drawn"]
            if rows:
                before = _parts_of(versions, data.conn, vid)
                earlier = {"row": rows[-1], "parts": before}
                break
        return {"statement": statement, "parts": parts, "earlier": earlier}
    found = data._read(read)
    earlier = found["earlier"]
    if earlier is not None:
        file = productdrawing.read_file(copy, f"{earlier['row']['hash']}.json")
        try:
            tree = json.loads(file[0].decode("utf-8")) if file else None
        except ValueError:
            tree = None
        if isinstance(tree, dict):
            now, then = _signature(found["parts"]), _signature(earlier["parts"])
            found["earlier"] = {"tree": tree, "frame": earlier["row"]["frame"],
                                "changed": sorted(p for p in now if p in then and now[p] != then[p]),
                                "new": sorted(p for p in now if p not in then),
                                "dropped": sorted(p for p in then if p not in now)}
        else:
            found["earlier"] = None
    return found


# ---- the answer --------------------------------------------------------------------------------

def _clean(block):
    """A block as the kit writes it: the answer's shape gives every key, so a key that is empty is left out. Anything else
    (a key the kit does not have, a block that is not an object) is kept as it is, for `validate_tree` to refuse."""
    if not isinstance(block, dict):
        return block
    out = {}
    for key, value in block.items():
        if key in ("part", "text") and value == "" or key in ("items", "children") and value == []:
            continue
        out[key] = [_clean(c) for c in value] if key == "children" and isinstance(value, list) else value
    return out


def _find(block, part: str):
    """The block in the tree that carries `part`, or None."""
    if not isinstance(block, dict):
        return None
    if block.get("part") == part:
        return block
    for child in block.get("children") if isinstance(block.get("children"), list) else []:
        found = _find(child, part)
        if found is not None:
            return found
    return None


def keep_unchanged(tree, earlier_tree, kept: list[str]):
    """Put back, from the earlier tree, the block of each part in `kept` (the main parts that did not change) wherever the new
    tree carries it, so a model that touched a part it was told to keep does not change it. A tagged part the new tree placed
    inside the block stays tagged: its new block takes the place of the old one in the copy. Returns the tree."""
    for part in kept:
        was, now = _find(earlier_tree, part), _find(tree, part)
        if was is not None and now is not None and was != now:
            inside = _tagged_blocks(now)
            back = _copy.deepcopy(was)
            _swap_tagged_inside(back, inside)
            now.clear()
            now.update(back)
    return tree


def _tagged_blocks(block) -> dict:
    """Every tagged block under `block` (not `block` itself), by part id."""
    out: dict = {}
    kids = block.get("children")
    for c in kids if isinstance(kids, list) else []:
        if isinstance(c, dict):
            if isinstance(c.get("part"), str):
                out.setdefault(c["part"], c)
            else:
                for k, v in _tagged_blocks(c).items():
                    out.setdefault(k, v)
    return out


def _swap_tagged_inside(block, inside: dict) -> None:
    """In `block` (a copy put back), replace each descendant block that carries a `part` with the new tree's block for that part
    when it had one inside the old block, and drop it otherwise (the new tree carries that part elsewhere), so a copy put back
    never brings a changed part's old block with it."""
    kids = block.get("children")
    if not isinstance(kids, list):
        return
    out = []
    for c in kids:
        if isinstance(c, dict) and isinstance(c.get("part"), str):
            if c["part"] in inside:
                out.append(inside[c["part"]])
            continue
        if isinstance(c, dict):
            _swap_tagged_inside(c, inside)
        out.append(c)
    block["children"] = out


def _tagged(block) -> list[str]:
    out = []
    if isinstance(block, dict):
        if isinstance(block.get("part"), str):
            out.append(block["part"])
        for child in block.get("children") or []:
            out += _tagged(child)
    return out


def _reason(e: Exception) -> str:
    if isinstance(e, (assistant.SuggestionError, ProductDrawingError)):
        return str(e)
    return GENERIC


def _run(copy, version_id: str, signer: str, request: dict, main_parts: list[str], earlier: dict | None, kept: list[str]) -> None:
    """The background run: ask, check, keep, record, and write the end state (`done` or `refused` with its reason)."""
    try:
        try:
            raw = assistant._anthropic_answer(request)
            if not isinstance(raw, dict) or set(raw) != {"frame", "tree"}:
                raise ProductDrawingError(NO_ANSWER_SHAPE)
            frame = raw["frame"]
            if frame not in ALL_FRAMES:
                raise ProductDrawingError(NO_FRAME)
            tree = _clean(raw["tree"])
            if earlier is not None and earlier["frame"] == frame:
                tree = keep_unchanged(tree, earlier["tree"], kept)
            tree = productdrawing.validate_tree(tree, main_parts, frame)
            digest = productdrawing.store_tree(copy, tree)
            productdrawing.record_drawing(copy, version=version_id, source="drawn", frame=frame, hash=digest, ext="json",
                                          regions=_compact(sorted(set(_tagged(tree)))), by=signer)
            _write_state(copy, version_id, "done")
        except Exception as e:
            if not isinstance(e, (assistant.SuggestionError, ProductDrawingError)):
                print(f"product drawing {version_id} failed: {type(e).__name__}", flush=True)
            _write_state(copy, version_id, "refused", _reason(e))
    finally:
        with _lock:
            _threads.pop((str(copy), version_id), None)


def maybe_start(copy, data, person, claude_code: bool) -> None:
    """Start at most one background drawing for the newest current version this laptop's `person` signed that has no drawing
    and no run: only when `person` is the version's signer (the name as recorded, compared without regard to capitals) and
    the assistant has a key or `claude_code` is true (never the relay). Returns at once. A run that is running or finished is
    never started again; one that ended refused is not retried."""
    if not person or not (assistant._key() or claude_code):
        return
    mine = [v for v in data._versions() if v["current"] and isinstance(v["signer"], str) and v["signer"].casefold() == person.casefold()]
    if not mine:
        return
    version_id = mine[0]["id"]   # newest first
    with _lock:
        if _read_state(copy, version_id) is not None or any(d["version"] == version_id for d in _drawings(data)):
            return
        try:
            found = _gather(data, copy, version_id)
        except Exception:
            return
        mains = [p["id"] for p in found["parts"] if p["parent"] is None]
        if not mains:
            return
        frame = pick_frame(found["statement"], found["parts"])
        earlier = found["earlier"]
        request = request_body({"statement": found["statement"], "parts": found["parts"]}, frame, earlier)
        kept = [p for p in mains if earlier is not None and p not in earlier["changed"] and p not in earlier["new"]]
        if not _claim(copy, version_id):
            return
        thread = threading.Thread(target=_run, args=(copy, version_id, mine[0]["signer"], request, mains, earlier, kept),
                                  daemon=True, name=f"product drawing {version_id}")
        _threads[(str(copy), version_id)] = thread
    thread.start()
