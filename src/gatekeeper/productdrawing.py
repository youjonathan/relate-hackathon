"""The product drawn (docs/product-drawing.md): the drawing of the team's product beside the Product screen's text, one for
each signed version. This module is the contract every piece of the build shares: the kind and link names, the limits, the
kit of blocks and the frames, the slip lines, the write of a drawing record, and the signatures of the functions the other pieces fill in.
A `ProductDrawing` is a helper's record, written through the running gatekeeper as the laptop's one helper identity after a
person's click or the assistant's finished drawing (`by` is the person), the way `pins.record_picture` writes a Picture.
Never a person's signature, never a passkey prompt. The newest one for a version is in force. The plain fallback (labelled
boxes) is never recorded: it is worked out on each read and is the same on every laptop.

Every value is kept as text. This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES`
from here (tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import hashlib
import json
import re
import secrets
from pathlib import Path

DRAWING = "ProductDrawing"
DRAWING_FIELDS = ("at", "by", "source", "frame", "hash", "ext", "regions")
SOURCES = ("drawn", "picture")
EXTS = {"drawn": ("json",), "picture": ("png", "jpg")}
DIR_NAME = "drawings"            # `<copy>/drawings/<hash>.json`, and `SHARED/drawings/` in the shared folder
REGIONS_MAX = 2000
BY_MAX = 100
HASH = re.compile(r"[0-9a-f]{64}")
FILE_NAME = re.compile(r"([0-9a-f]{64})\.json")
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")
UNDERNEATH_TITLE = re.compile(r"groundwork", re.IGNORECASE)   # the title of the part that holds the project's setup (screen-product-drawn.js GROUNDWORK)
_EPS = 1e-9

# the frames a drawing sits in (hand-made templates in the app); a person may switch among them from a short menu
FRAMES = ("phone", "browser", "desktop", "terminal", "diagram")
FRAMES_EXTRA = ("android", "tablet", "windows")   # optional frames
ALL_FRAMES = FRAMES + FRAMES_EXTRA

# the fixed kit of blocks the assistant lays out (never markup). A block is
# {"type", "part"?: a part id, "text"?: str, "items"?: [str], "children"?: [block]}; `group` is the container
BLOCKS = ("chat_thread", "keyboard", "chip_row", "list", "card", "toolbar", "form", "map_tile", "image", "text",
          "nav_bar", "sidebar", "prompt_line", "group")
BLOCK_KEYS = ("type", "part", "text", "items", "children")
TEXT_MAX = 120          # characters in a block's `text` and in each of its `items`
ITEMS_MAX = 12          # entries in a block's `items`
DEPTH_MAX = 4           # levels of `children` (the top block is level 1)
BLOCKS_MAX = 60         # blocks in a whole tree
TREE_BYTES_MAX = 20_000  # bytes of the tree as stored (compact JSON, UTF-8)
_ALWAYS = ("chat_thread", "chip_row", "list", "card", "toolbar", "form", "image", "text", "nav_bar", "group")
FRAME_BLOCKS = {   # which block types each frame allows
    "phone": _ALWAYS + ("keyboard", "map_tile"),
    "android": _ALWAYS + ("keyboard", "map_tile"),
    "tablet": _ALWAYS + ("keyboard", "map_tile", "sidebar"),
    "browser": _ALWAYS + ("sidebar", "map_tile"),
    "desktop": _ALWAYS + ("sidebar", "map_tile"),
    "windows": _ALWAYS + ("sidebar", "map_tile"),
    "terminal": ("text", "list", "prompt_line", "group"),
    "diagram": ("text", "list", "card", "image", "group"),
}
# what a read may say the drawing shows; the `live-*` values are a later slice, not built here
SHOWS = ("drawn", "picture", "plain")
SHOWS_LATER = ("live-website", "live-cli", "live-phone-web", "live-desktop-web")
SHOWS_LINE_DRAWN = "Drawn from the plan"  # stand-in words (picks page)

# the slip lines the laptop's helper needs to record a drawing
SLIP_LINES = (
    f"add {DRAWING} ({', '.join(DRAWING_FIELDS)})",
    f"link {DRAWING} DRAWS Version",
    f"link {DRAWING} DRAWN_ON Picture")

_LINKS = {"DRAWS": {(DRAWING, "Version")}, "DRAWN_ON": {(DRAWING, "Picture")}}

NO_KINDS = "This copy's kinds have no product drawings yet; ./start offers the upgrade."  # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow product drawings yet; ./start offers a newer one."  # stand-in words (picks page)
NOT_UP = "All-Nighter is not running, so nothing was recorded."  # stand-in words (picks page)


class ProductDrawingError(Exception):
    """A plain one-line reason a drawing is refused or cannot be recorded."""


def drawing_id(copy_name: str) -> str:
    """A new drawing's id: `productdrawing-<copy>-<16 random hex>`."""
    from . import actions
    return f"{actions.id_prefix(DRAWING, copy_name)}{secrets.token_hex(8)}"


# ---- what the kinds and the slip allow ---------------------------------------------------------

def _kinds_allow(kinds) -> bool:
    return (DRAWING in kinds.fields and set(DRAWING_FIELDS) <= set(kinds.fields[DRAWING])
            and all(pair in kinds.links.get(link, ()) for link, pairs in _LINKS.items() for pair in pairs))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording drawings: (True, "") or (False, the plain
    reason)."""
    from . import research, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _kinds_allow(kinds):
        return False, NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, NOT_UP
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    if not talkrecords._slip_allows(book.current(helper), kinds, SLIP_LINES):
        return False, NO_SLIP
    return True, ""


# ---- recording ---------------------------------------------------------------------------------

def _regions_text(source: str, regions) -> str:
    """The `regions` field as compact JSON text of at most `REGIONS_MAX` characters. A picture's is a list of
    `{"part","x","y","w","h"}` with fractions 0 to 1 inside the picture; a drawn one's is the sorted list of the part ids its tree tagged."""
    from . import pins
    if isinstance(regions, str):
        try:
            regions = json.loads(regions)
        except ValueError:
            raise ProductDrawingError("the regions are not JSON, so nothing was recorded") from None
    if not isinstance(regions, list):
        raise ProductDrawingError("the regions are not a list, so nothing was recorded")
    try:
        if source == "drawn":
            ids = sorted({pins._id(p, "part") for p in regions})
            if len(ids) != len(regions):
                raise ProductDrawingError("the drawing names a part twice, so nothing was recorded")
            value = ids
        else:
            value = []
            for r in regions:
                if not isinstance(r, dict) or set(r) != {"part", "x", "y", "w", "h"}:
                    raise ProductDrawingError("a region is not {part, x, y, w, h}, so nothing was recorded")
                x, y, w, h = (pins._fraction(r[k], k) for k in ("x", "y", "w", "h"))
                if x + w > 1 + _EPS or y + h > 1 + _EPS:
                    raise ProductDrawingError("a region runs past the picture's edge, so nothing was recorded")
                value.append({"part": pins._id(r["part"], "part"), "x": float(pins._frac_text(x)), "y": float(pins._frac_text(y)),
                              "w": float(pins._frac_text(w)), "h": float(pins._frac_text(h))})
            if len({r["part"] for r in value}) != len(value):
                raise ProductDrawingError("a part is boxed twice, so nothing was recorded")
    except pins.PinsError as e:
        raise ProductDrawingError(str(e)) from None
    text = json.dumps(value, separators=(",", ":"))
    if len(text) > REGIONS_MAX:
        raise ProductDrawingError(f"the regions are {len(text)} characters, longer than the {REGIONS_MAX} allowed, so nothing was recorded")
    return text


def _ready(copy: Path):
    """The copy's name and the gate, after the checks every write makes: a copy folder, the kinds, `up` answering and the
    slip. Raises ProductDrawingError."""
    from . import client, hooks, research, talkrecords
    name = client.copy_name(copy)
    if name is None:
        raise ProductDrawingError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise ProductDrawingError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise ProductDrawingError("All-Nighter was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise ProductDrawingError(NOT_UP)
    ok, why = may_record(copy)
    if not ok:
        raise ProductDrawingError(why)
    return name, ctx


def record_drawing(copy, *, version, source, frame, hash, ext, regions, by, picture=None) -> str:
    """Record the drawing of one signed version (the file is already stored: a drawn tree at `<copy>/drawings/<hash>.json`, a
    picture at `<copy>/pictures/<hash>.<ext>` and recorded as a `Picture`): a `ProductDrawing` item `DRAWS` the `version`,
    and `DRAWN_ON` the `picture` (a Picture's id) when `source` is `picture`. `source` is `drawn` or `picture`, `frame` one of
    `ALL_FRAMES`, `hash` the sha256 hex of the file, `ext` `json` for a drawn tree and `png` or `jpg` for a picture, `regions` as `_regions_text` takes it
    (at most `REGIONS_MAX` characters), `by` the person who clicked. Returns the drawing's id; raises ProductDrawingError,
    one plain line, with nothing recorded."""
    from . import pins, research
    copy = Path(copy)
    if source not in SOURCES:
        raise ProductDrawingError(f"the drawing's source is not one of {', '.join(SOURCES)}, so nothing was recorded")
    if not isinstance(hash, str) or not HASH.fullmatch(hash):
        raise ProductDrawingError("the drawing's hash is not 64 lowercase hex characters, so nothing was recorded")
    if ext not in EXTS[source]:
        raise ProductDrawingError(f"a {source}'s file is not {' or '.join(EXTS[source])}, so nothing was recorded")
    if frame not in ALL_FRAMES:
        raise ProductDrawingError(f"the frame is not one of {', '.join(ALL_FRAMES)}, so nothing was recorded")
    if source == "picture" and not picture:
        raise ProductDrawingError("a picture drawing needs the picture it is drawn on, so nothing was recorded")
    if source == "drawn" and picture:
        raise ProductDrawingError("a drawn tree is not drawn on a picture, so nothing was recorded")
    try:
        version = pins._id(version, "version")
        picture = pins._id(picture, "picture") if picture else None
        fields = {"by": pins._text(by, "name of who recorded it", BY_MAX), "source": source, "frame": frame, "hash": hash, "ext": ext,
                  "regions": _regions_text(source, regions)}
    except pins.PinsError as e:
        raise ProductDrawingError(str(e)) from None
    name, ctx = _ready(copy)
    wanted = [(version, "Version"), *([(picture, "Picture")] if picture else [])]
    try:
        found = research.read_items(copy, [item for item, _ in wanted])
    except research.ResearchError as e:
        raise ProductDrawingError(str(e)) from None
    for item, kind in wanted:
        if found.get(item, ("",))[0] != kind:
            raise ProductDrawingError(f"{item} is not {'a signed version' if kind == 'Version' else 'a picture'}, so nothing was recorded")
    did = drawing_id(name)
    steps = [("drawing", {"action": "add_item", "kind": DRAWING, "item_id": did, "fields": fields}),
             research._link_step("DRAWS", did, version), *([research._link_step("DRAWN_ON", did, picture)] if picture else [])]
    try:
        research._run(ctx, steps, True, "product drawing")
    except research.ResearchError as e:
        raise ProductDrawingError(str(e)) from None
    return did


# ---- checking a tree (piece "core") ------------------------------------------------------------

def _bad(why: str):
    return ProductDrawingError(f"the drawing is refused whole: {why}")  # stand-in words (picks page)


def _check_text(value, what: str) -> str:
    if not isinstance(value, str):
        raise _bad(f"{what} is not text")
    if _BAD_CHAR.search(value):
        raise _bad(f"{what} holds a control character")
    if len(value) > TEXT_MAX:
        raise _bad(f"{what} is {len(value)} characters, longer than the {TEXT_MAX} allowed")
    return value


def _clean_block(block, level: int, state: dict, allowed, wanted) -> dict:
    """The cleaned copy of one block and its children. `allowed` is the set of types the frame takes (None: any kit block),
    `wanted` the set of part ids a block may name (None: any well-formed id; only the structure is checked)."""
    from .schema import ITEM_ID
    if level > DEPTH_MAX:
        raise _bad(f"it is nested more than {DEPTH_MAX} levels deep")
    state["blocks"] += 1
    if state["blocks"] > BLOCKS_MAX:
        raise _bad(f"it has more than {BLOCKS_MAX} blocks")
    if not isinstance(block, dict):
        raise _bad("a block is not an object")
    extra = [k for k in block if k not in BLOCK_KEYS]
    if extra:
        raise _bad(f"a block has a key that is not in the kit ({str(extra[0])[:40]})")
    kind = block.get("type")
    if not isinstance(kind, str) or kind not in BLOCKS:
        raise _bad(f"a block's type is not in the kit ({str(kind)[:40]})")
    if allowed is not None and kind not in allowed:
        raise _bad(f"a {kind} block is not allowed in this frame")
    out = {"type": kind}
    if "part" in block:
        part = block["part"]
        if not isinstance(part, str) or not ITEM_ID.fullmatch(part):
            raise _bad("a block's part is not a part id")
        if part in state.get("under", ()):
            raise _bad(f"a block names {part}, which is underneath the product (its setup) and has no spot")
        if wanted is not None and part not in wanted:
            raise _bad(f"a block names {part}, which is not a live top-level part of the version")
        state["parts"][part] = state["parts"].get(part, 0) + 1
        out["part"] = part
    if "text" in block:
        out["text"] = _check_text(block["text"], "a block's text")
    if "items" in block:
        items = block["items"]
        if not isinstance(items, list):
            raise _bad("a block's items are not a list")
        if len(items) > ITEMS_MAX:
            raise _bad(f"a block has {len(items)} items, more than the {ITEMS_MAX} allowed")
        out["items"] = [_check_text(i, "an item") for i in items]
    if "children" in block:
        kids = block["children"]
        if not isinstance(kids, list):
            raise _bad("a block's children are not a list")
        out["children"] = [_clean_block(k, level + 1, state, allowed, wanted) for k in kids]
    return out


def _compact(tree) -> bytes:
    return json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def check_structure(tree) -> dict:
    """The cleaned tree when it is made only of kit blocks and `BLOCK_KEYS` within the caps; no frame and no parts are
    known (a file that arrives from the shared folder). Raises ProductDrawingError."""
    return _checked(tree, None, None)


def _checked(tree, frame, part_ids, underneath=()) -> dict:
    allowed = None
    if frame is not None:
        if frame not in FRAME_BLOCKS:
            raise _bad(f"the frame is not one of {', '.join(ALL_FRAMES)}")
        allowed = set(FRAME_BLOCKS[frame])
    wanted = None if part_ids is None else set(part_ids)
    state = {"blocks": 0, "parts": {}, "under": set(underneath)}
    out = _clean_block(tree, 1, state, allowed, wanted)
    if wanted is not None:
        for part in sorted(wanted):
            n = state["parts"].get(part, 0)
            if n == 0:
                raise _bad(f"the part {part} is on no block")
            if n > 1:
                raise _bad(f"the part {part} is on {n} blocks, not one")
    if len(_compact(out)) > TREE_BYTES_MAX:
        raise _bad(f"it is longer than the {TREE_BYTES_MAX} bytes allowed")
    return out


def validate_tree(tree, part_ids: list[str], frame: str, underneath=()) -> dict:
    """The cleaned deep copy of `tree` (a block, see `BLOCKS`), or ProductDrawingError, one plain line: only kit blocks and
    `BLOCK_KEYS`, only the types `FRAME_BLOCKS[frame]` allows, the caps (`TEXT_MAX`, `ITEMS_MAX`, `DEPTH_MAX`, `BLOCKS_MAX`,
    `TREE_BYTES_MAX`), no control character in a text, every id in `part_ids` (the version's IN IT parts: its live top-level
    parts that are not underneath parts, `is_underneath`) on exactly one block's `part` and no block naming another id (a
    nested part's id included: nested parts sit inside their parent's block and are not tagged; an id in `underneath` is
    refused with its own line); the whole answer is refused, never partly kept."""
    if not isinstance(part_ids, (list, tuple, set)):
        raise _bad("the version's parts are not a list")
    return _checked(tree, frame, list(part_ids), underneath)


def tagged_parts(tree) -> list[str]:
    """The sorted part ids a (validated) tree names."""
    found: set[str] = set()
    stack = [tree]
    while stack:
        block = stack.pop()
        if "part" in block:
            found.add(block["part"])
        stack.extend(block.get("children", ()))
    return sorted(found)


# ---- the plain fallback -------------------------------------------------------------------------

def _label(text, limit: int = TEXT_MAX) -> str:
    text = _BAD_CHAR.sub(" ", str(text if text is not None else "")).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def fallback_tree(frame: str, name: str, parts: list[dict]) -> dict:
    """The deterministic labelled-box tree for the product called `name` in `frame`. `parts` are `{"id","title","parent"}` in
    plan order. The root is a `group` holding the frame's natural top block (a `nav_bar` with the name; a `text` in a diagram,
    which has no bar; a `prompt_line` in a terminal) and then one block per IN IT part (a top-level part, whose parent is none or
    not in `parts`, that is not an underneath part, `is_underneath`) carrying its `part` and its title: a `card`, in a terminal a `text`. Nested parts are `text` children
    inside their parent's block, without a `part`; below `DEPTH_MAX` levels the rest are siblings at the deepest level. With
    more than `BLOCKS_MAX` blocks the nested parts' titles go into the parent's `items` instead. No model call."""
    if frame not in FRAME_BLOCKS:
        raise ProductDrawingError(f"the frame is not one of {', '.join(ALL_FRAMES)}")
    ids = {p["id"] for p in parts}
    kids: dict[str, list[dict]] = {}
    tops: list[dict] = []
    for p in parts:
        if p.get("parent") in ids and p["parent"] != p["id"]:
            kids.setdefault(p["parent"], []).append(p)
        elif not is_underneath(p.get("title")):   # an underneath part (and what is inside it) has no spot
            tops.append(p)
    box = "text" if frame == "terminal" else "card"
    name_text = _label(name)
    if frame == "terminal":
        top = {"type": "prompt_line", **({"text": name_text} if name_text else {})}
    elif frame == "diagram":
        top = {"type": "text", **({"text": name_text} if name_text else {})}
    else:
        top = {"type": "nav_bar", **({"text": name_text} if name_text else {})}

    def descendants(pid, seen):
        out = []
        for k in kids.get(pid, ()):
            if k["id"] not in seen:
                seen.add(k["id"])
                out.append(k)
                out.extend(descendants(k["id"], seen))
        return out

    def nested(pid, level, seen):   # the text blocks inside a block at `level`
        out = []
        for k in kids.get(pid, ()):
            if k["id"] in seen:
                continue
            seen.add(k["id"])
            block = {"type": "text", "text": _label(k.get("title"))}
            if level + 1 >= DEPTH_MAX:
                out.append(block)
                out.extend({"type": "text", "text": _label(d.get("title"))} for d in descendants(k["id"], seen))
            else:
                below = nested(k["id"], level + 1, seen)
                if below:
                    block["children"] = below
                out.append(block)
        return out

    def build(nest: bool) -> dict:
        blocks = []
        for p in tops:
            block = {"type": box, "part": p["id"], "text": _label(p.get("title"))}
            seen = {p["id"]}
            if nest:
                below = nested(p["id"], 2, seen)
                if below:
                    block["children"] = below
            else:
                titles = [_label(d.get("title")) for d in descendants(p["id"], seen)][:ITEMS_MAX]
                if titles:
                    block["items"] = titles
            blocks.append(block)
        return {"type": "group", "children": [top, *blocks]}

    def count(block):
        return 1 + sum(count(c) for c in block.get("children", ()))

    tree = build(True)
    if count(tree) > BLOCKS_MAX:
        tree = build(False)
    if count(tree) > BLOCKS_MAX:
        raise ProductDrawingError(f"there are more than {BLOCKS_MAX - 2} parts, too many to draw as boxes")  # stand-in words (picks page)
    return tree


# ---- the stored files ---------------------------------------------------------------------------

def drawings_dir(copy) -> Path:
    return Path(copy) / DIR_NAME


def checked_bytes(data, hash: str) -> bool:
    """Whether `data` is a drawing file called `<hash>.json`: at most `TREE_BYTES_MAX` bytes, hashing to its name, UTF-8 JSON
    (no NaN) and a tree that passes `check_structure`. Part membership cannot be known here; `read` re-checks it."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > TREE_BYTES_MAX:
        return False
    if hashlib.sha256(data).hexdigest() != hash:
        return False
    try:
        def no_constant(_):
            raise ValueError("not JSON")
        tree = json.loads(bytes(data).decode("utf-8"), parse_constant=no_constant)
        check_structure(tree)
    except (ValueError, RecursionError, ProductDrawingError):
        return False
    return True


def store_tree(copy, tree) -> str:
    """Keep a validated tree at `<copy>/drawings/<hash>.json` as compact JSON with sorted keys (so the same tree is the same
    file on every laptop) and return the sha256 hex of its bytes. An identical file already there is fine; add only."""
    from . import pictures
    cleaned = check_structure(tree)
    data = _compact(cleaned)
    digest = hashlib.sha256(data).hexdigest()
    folder = drawings_dir(copy)
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ProductDrawingError("this copy's drawings folder is not a folder, so nothing was kept")
    folder.mkdir(exist_ok=True)
    path = folder / f"{digest}.json"
    if not checked_bytes(pictures.read_plain(path, TREE_BYTES_MAX), digest):
        pictures.write_new(path, data)
    return digest


def read_file(copy, name) -> tuple[bytes, str] | None:
    """`(bytes, "application/json")` of the stored drawing file `name` (`<64 hex>.json`), or None when it is not here, is a
    link or fails its check (`checked_bytes`)."""
    from . import pictures
    m = FILE_NAME.fullmatch(name) if isinstance(name, str) else None
    folder = drawings_dir(copy)
    if not m or not pictures._plain_dir(folder):
        return None
    data = pictures.read_plain(folder / name, TREE_BYTES_MAX)
    if data is None or not checked_bytes(data, m.group(1)):
        return None
    return data, "application/json"


def _stored_tree(copy, hash) -> dict | None:
    got = read_file(copy, f"{hash}.json") if isinstance(hash, str) else None
    return json.loads(got[0]) if got else None


# ---- reading what the graph holds ---------------------------------------------------------------

_DRAWINGS = ("MATCH (d:ProductDrawing)-[:DRAWS]->(v:Version) OPTIONAL MATCH (d)-[:DRAWN_ON]->(p:Picture) "
             "RETURN d.id AS id, d.at AS at, d.by AS by, d.source AS source, d.frame AS frame, d.hash AS hash, d.ext AS ext, "
             "d.regions AS regions, v.id AS version, p.id AS picture, p.width AS width, p.height AS height ORDER BY d.id")
_PICTURE = "MATCH (p:Picture {id: $id}) RETURN p.id AS id, p.hash AS hash, p.ext AS ext, p.width AS width, p.height AS height"
_VERSION_EXISTS = "MATCH (v:Version {id: $id}) RETURN v.id AS id"
NOT_A_VERSION = "That is not a signed version."  # stand-in words (picks page)
NOT_A_PICTURE = "That is not a picture the team has."  # stand-in words (picks page)
BAD_BODY = "The drawing's details are not in the form expected."  # stand-in words (picks page)
NO_FRAME_FOR_PICTURE = "A picture has no frame to switch."  # stand-in words (picks page)
NOT_A_FRAME = f"The frame is not one of {', '.join(ALL_FRAMES)}."  # stand-in words (picks page)


def _context(data, version_id) -> dict:
    """What the read and the two writes share, for the version asked: its live parts (`{id: {"title","parent"}}`, a part
    whose parent is the version itself is top-level), the versions it replaced nearest first, and each version's newest
    ProductDrawing. Raises `appwrites.WriteError(404)` for an id that is not a version."""
    from . import sorting
    from .appwrites import WriteError
    from .pagedata import PageDataError
    versions = {v["id"]: v for v in data.changes()["changes"]}
    if version_id not in versions:
        raise WriteError(404, NOT_A_VERSION)
    ancestors, queue = [], list(versions[version_id]["replaces"])
    while queue:
        older = queue.pop(0)
        if older in ancestors or older == version_id or older not in versions:
            continue
        ancestors.append(older)
        queue.extend(versions[older]["replaces"])

    def ask():
        live = sorting.live_under(data.conn, version_id)[0]
        older = {a: sorting.live_under(data.conn, a)[0] for a in ancestors}
        try:
            rows = data._rows(_DRAWINGS)
        except PageDataError:   # a copy whose graph has no product drawings yet
            rows = []
        return live, older, rows
    live, older, rows = data._read(ask)
    rows = [r for r in rows if r["source"] in SOURCES]
    seqs = _tied_seqs(data, rows)
    key = lambda r: (r["at"] or "", seqs.get(r["id"], -1), r["id"])
    newest: dict[str, dict] = {}
    for r in rows:
        if r["version"] not in newest or key(r) > key(newest[r["version"]]):
            newest[r["version"]] = r
    return {"version": versions[version_id], "live": live, "ancestors": ancestors, "older": older, "drawings": newest}


def _tied_seqs(data, rows) -> dict[str, int]:
    """`{drawing id: its record's seq in the change log}` for drawings of one version written in the same second (`at` is whole
    seconds): this copy numbers its own records in the order it wrote them, so the later click wins. The log is read only when
    two tie; drawings from different copies that tie fall back to the id."""
    seen: dict[tuple, list] = {}
    for r in rows:
        seen.setdefault((r["version"], r["at"]), []).append(r["id"])
    tied = {i for ids in seen.values() if len(ids) > 1 for i in ids}
    out: dict[str, int] = {}
    if tied:
        for e in data._log_entries()[0]:
            rec = e.get("record") or {}
            act = rec.get("action") or {}
            if act.get("action") == "add_item" and act.get("item_id") in tied and isinstance(rec.get("seq"), int):
                out[act["item_id"]] = rec["seq"]
    return out


def is_underneath(title) -> bool:
    """Whether a part with this title sits underneath the product: the part that holds the project's setup, which the Product
    screen lists in its quiet "Underneath:" line and not in "IN IT" (`UNDERNEATH_TITLE`: the title is the only mark the plan
    gives it, the screen's rule in `screen-product-drawn.js`). An underneath part has no spot on the drawing."""
    return UNDERNEATH_TITLE.fullmatch(str(title if title is not None else "")) is not None


def _top_ids(live: dict, version_id: str) -> list[str]:
    """The IN IT parts: the live top-level parts that are not underneath parts; each has exactly one block."""
    return [p for p, f in live.items() if f["parent"] == version_id and not is_underneath(f["title"])]


def _underneath_ids(live: dict, version_id: str) -> list[str]:
    return [p for p, f in live.items() if f["parent"] == version_id and is_underneath(f["title"])]


def _plan_order(live: dict, version_id: str) -> list[dict]:
    """The live parts as `{"id","title","parent"}` (parent None for a top-level part), in plan order: by title (numbers
    in order), then id; a nested part follows the siblings of its level."""
    def key(p):
        title = str(live[p]["title"] or "")
        return ([int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", title)], p)
    rows = []
    for p in sorted(live, key=lambda p: key(p)):
        parent = live[p]["parent"]
        rows.append({"id": p, "title": str(live[p]["title"] or p), "parent": None if parent == version_id else parent})
    return rows


def _builders(data, version_id: str, rows: list[dict] | None = None) -> dict[str, str]:
    """`{part id: the name of the helper building it}`: the first helper (the page's order) whose work serves the part or a
    part nested inside it (a part with no helper of its own takes the one of its nearest nested part that has one, by the rows'
    order). A replaced version, or one the sorting cannot read, has none."""
    from . import sorting
    from .pagedata import NotFound, PageDataError
    try:
        helpers = data.change(version_id)["helpers"]
    except (NotFound, PageDataError, sorting.SortingChanged):
        return {}
    serving: dict[str, str] = {}
    for h in helpers:
        for w in h.get("works", ()):
            for c in w.get("choices", ()):
                serving.setdefault(c["id"], h["name"])
    kids: dict[str, list[str]] = {}
    for r in rows or ():
        if r.get("parent"):
            kids.setdefault(r["parent"], []).append(r["id"])
    for r in rows or ():
        if r["id"] in serving:
            continue
        level, seen = kids.get(r["id"], []), {r["id"]}
        while level:   # nearest nested part first
            found = next((k for k in level if k in serving), None)
            if found is not None:
                serving[r["id"]] = serving[found]
                break
            seen.update(level)
            level = [k for p in level for k in kids.get(p, []) if k not in seen]
    return serving


def _sketch_state(copy, version_id) -> dict:
    from . import productsketch
    try:
        got = productsketch.status(copy, version_id)
    except NotImplementedError:
        return {"state": "none"}
    return got if isinstance(got, dict) and got.get("state") in ("none", "running", "refused", "done") else {"state": "none"}


def _plain_frame(version, rows) -> str:
    from . import productsketch
    try:
        frame = productsketch.pick_frame(version.get("product") or version.get("sentence") or "", rows)
    except NotImplementedError:
        return "diagram"
    except Exception:   # the assistant's pick is never worth a broken page
        return "diagram"
    return frame if frame in ALL_FRAMES else "diagram"


def _utc(at) -> str:
    """`at` as ISO UTC (`2026-12-10T11:40:00Z`), or "" when it is not a time; the screen shows it in the page's own time."""
    from datetime import datetime, timezone
    try:
        found = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if found.tzinfo is None:
        found = found.astimezone()
    return found.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _picture_regions(text) -> list[dict]:
    try:
        found = json.loads(text)
    except (TypeError, ValueError):
        return []
    if not isinstance(found, list):
        return []
    return [{"part": r["part"], "x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]} for r in found
            if isinstance(r, dict) and set(r) == {"part", "x", "y", "w", "h"}]


def _frames_for(frame: str) -> list[str]:
    return list(FRAMES) + ([frame] if frame in FRAMES_EXTRA else [])


def read(copy, data, person, version_id) -> dict:
    """The answer of `GET /api/product/drawing?version=<id>` (docs/product-drawing.md, "The read answer"). Raises
    `appwrites.WriteError(404)` for an id that is not a version."""
    from . import pictures
    ctx = _context(data, version_id)
    version, live = ctx["version"], ctx["live"]
    rows = _plan_order(live, version_id)
    top = set(_top_ids(live, version_id))
    under = _underneath_ids(live, version_id)
    sketch = _sketch_state(copy, version_id)
    ok, why = may_record(copy)
    shown_version, found = None, None
    for v in (version_id, *ctx["ancestors"]):
        if v in ctx["drawings"]:
            shown_version, found = v, ctx["drawings"][v]
            break
    shown_live = live if shown_version == version_id else ctx["older"].get(shown_version, {})
    shown_top = set(_top_ids(shown_live, shown_version)) if shown_version else set()
    shown_under = _underneath_ids(shown_live, shown_version) if shown_version else []
    answer = {"version": version_id, "shows": "plain", "shows_line": SHOWS_LINE_DRAWN, "from_version": None, "frame": "diagram",
              "frames": [], "tree": None, "picture": None, "regions": [], "parts": [], "sketch": sketch,
              "can_record": ok, "can_record_why": why}
    state_of: dict[str, str] = {}
    dropped: dict[str, dict] = {}
    if found is not None and found["frame"] in ALL_FRAMES:
        if found["source"] == "drawn":
            try:
                stored = _stored_tree(copy, found["hash"])
                tree = validate_tree(stored, sorted(shown_top), found["frame"], shown_under) if stored is not None else None
            except ProductDrawingError:
                tree = None
            if tree is not None:
                answer.update(shows="drawn", frame=found["frame"], tree=tree)
                placed = set(tagged_parts(tree))
                for p in top:
                    state_of[p] = "live" if p in placed else ("being-drawn" if sketch["state"] == "running" else "not-placed")
        else:
            hash_, ext = found["hash"], found["ext"]
            if found["picture"] and pictures.path_of(copy, hash_, ext):
                regions = [r for r in _picture_regions(found["regions"]) if r["part"] in top or r["part"] in shown_live]
                boxed = {r["part"] for r in regions}
                try:
                    width, height = int(found["width"]), int(found["height"])
                except (TypeError, ValueError):
                    width = height = 0
                answer.update(shows="picture", shows_line="", frame=found["frame"],
                              picture={"hash": hash_, "ext": ext, "url": f"/api/pictures/{hash_}.{ext}", "width": width, "height": height,
                                       "at": _utc(found["at"])},
                              regions=regions)
                for p in top:
                    state_of[p] = "live" if p in boxed else "not-placed"
    if answer["shows"] == "plain":
        frame = _plain_frame(version, rows)
        try:
            tree = validate_tree(fallback_tree(frame, version.get("idea") or "Product", rows), sorted(top), frame, under)
        except ProductDrawingError:
            tree = None
        answer.update(frame=frame, tree=tree)
        state_of = {p: "live" for p in top}
    elif shown_version != version_id:
        answer["from_version"] = shown_version
        dropped = {p: f for p, f in shown_live.items() if p not in live}
    answer["frames"] = _frames_for(answer["frame"])
    builders = _builders(data, version_id, rows)
    parts = []
    for r in rows:
        p = r["id"]
        root = p
        for _ in range(DEPTH_MAX * 8):   # the top-level part this one sits in
            if root in top or live[root]["parent"] not in live:
                break
            root = live[root]["parent"]
        parts.append({"id": p, "title": r["title"], "state": state_of.get(root, "live"), "builder": builders.get(p), "parent": r["parent"]})
    for p in sorted(dropped):
        parent = dropped[p]["parent"]
        parts.append({"id": p, "title": str(dropped[p]["title"] or p), "state": "dropped", "builder": None,
                      "parent": parent if parent in dropped else None})
    answer["parts"] = parts
    return answer


# ---- the two writes -----------------------------------------------------------------------------

def _refusal(e: ProductDrawingError):
    from .appwrites import WriteError
    reason = str(e)
    return WriteError(409 if reason in (NO_KINDS, NO_SLIP, NOT_UP) or "did not answer" in reason else 422, reason)


def _body(body, *keys):
    from .appwrites import WriteError
    if not isinstance(body, dict) or set(body) != set(keys):
        raise WriteError(422, BAD_BODY)
    return [body[k] for k in keys]


def record_picture_route(copy, data, person, body) -> dict:
    """`POST /api/product/drawing/picture` for `body` `{"version","picture","regions"}`: records a picture drawing as `person`
    (frame `diagram`; a picture has none to show) and answers `{"drawing": id}`. The picture is a pins Picture, each region's
    part a live top-level part of the version, each part boxed once, fractions 0 to 1 with `x + w` and `y + h` at most 1.
    Raises `appwrites.WriteError(status, reason)` for a refusal."""
    from . import pictures, pins, sorting
    from .appwrites import WriteError
    from .schema import ITEM_ID
    version_id, picture_id, regions = _body(body, "version", "picture", "regions")
    if not isinstance(version_id, str) or not ITEM_ID.fullmatch(version_id):
        raise WriteError(422, NOT_A_VERSION)
    if not isinstance(picture_id, str) or not ITEM_ID.fullmatch(picture_id):
        raise WriteError(422, NOT_A_PICTURE)
    if not isinstance(regions, list):
        raise WriteError(422, "The regions are not a list.")  # stand-in words (picks page)
    ctx = _context(data, version_id)
    top = set(_top_ids(ctx["live"], version_id))
    rows = data._read(lambda: sorting.run(data.conn, _PICTURE, {"id": picture_id}))
    if not rows:
        raise WriteError(422, NOT_A_PICTURE)
    if pictures.path_of(copy, rows[0]["hash"], rows[0]["ext"]) is None:
        raise WriteError(422, pictures.NOT_HERE)
    seen = set()
    for r in regions:
        if not isinstance(r, dict) or set(r) != {"part", "x", "y", "w", "h"}:
            raise WriteError(422, "A region is not {part, x, y, w, h}.")  # stand-in words (picks page)
        if r["part"] not in top:
            raise WriteError(422, f"{str(r['part'])[:60]} is not a live top-level part of that version.")  # stand-in words (picks page)
        if r["part"] in seen:
            raise WriteError(422, "A part can be boxed only once.")  # stand-in words (picks page)
        seen.add(r["part"])
        try:
            x, y, w, h = (pins._fraction(r[k], k) for k in ("x", "y", "w", "h"))
        except pins.PinsError as e:
            raise WriteError(422, str(e)) from None
        if x + w > 1 + _EPS or y + h > 1 + _EPS:
            raise WriteError(422, "A box runs past the picture's edge.")  # stand-in words (picks page)
    try:
        did = record_drawing(copy, version=version_id, source="picture", frame="diagram", hash=rows[0]["hash"], ext=rows[0]["ext"],
                             regions=regions, by=person, picture=picture_id)
    except ProductDrawingError as e:
        raise _refusal(e) from None
    return {"drawing": did}


def record_frame_route(copy, data, person, body) -> dict:
    """`POST /api/product/drawing/frame` for `body` `{"version","frame"}`: records a new drawn ProductDrawing for the version
    under `frame` and answers `{"drawing": id}`. The tree is the version's own drawn tree when it still fits the new frame,
    else the plain fallback tree in that frame (the version has no drawing of its own, or its tree uses blocks the new frame
    does not allow). A version whose own drawing is a picture is refused: a picture has no frame. Raises
    `appwrites.WriteError(status, reason)` for a refusal."""
    from .appwrites import WriteError
    from .schema import ITEM_ID
    version_id, frame = _body(body, "version", "frame")
    if not isinstance(version_id, str) or not ITEM_ID.fullmatch(version_id):
        raise WriteError(422, NOT_A_VERSION)
    if frame not in ALL_FRAMES:
        raise WriteError(422, NOT_A_FRAME)
    ctx = _context(data, version_id)
    top = sorted(_top_ids(ctx["live"], version_id))
    under = _underneath_ids(ctx["live"], version_id)
    own = ctx["drawings"].get(version_id)
    if own is not None and own["source"] == "picture":
        raise WriteError(422, NO_FRAME_FOR_PICTURE)
    tree = None
    try:
        if own is not None and own["frame"] in ALL_FRAMES:
            stored = _stored_tree(copy, own["hash"])
            if stored is not None:
                validate_tree(stored, top, own["frame"], under)   # the tree must be sound where it is now
                tree = validate_tree(stored, top, frame, under)
    except ProductDrawingError:
        tree = None
    try:
        if tree is None:
            tree = validate_tree(fallback_tree(frame, ctx["version"].get("idea") or "Product", _plan_order(ctx["live"], version_id)), top, frame, under)
        digest = store_tree(copy, tree)
        did = record_drawing(copy, version=version_id, source="drawn", frame=frame, hash=digest, ext="json", regions=tagged_parts(tree), by=person)
    except ProductDrawingError as e:
        raise _refusal(e) from None
    return {"drawing": did}
