"""The product drawn (docs/product-drawing.md): the drawing of the team's product beside the Product screen's text, one for
each signed version. This module is the contract every piece of the build shares: the kind and link names, the limits, the
kit of blocks and the frames, the slip lines, the write of a drawing record, and the signatures of the functions the other pieces fill in.
A `ProductDrawing` is a helper's record, written through the running gatekeeper as the laptop's one helper identity after a
person's click or the assistant's finished drawing (`by` is the person), the way `pins.record_picture` writes a Picture.
Never a person's signature, never a passkey prompt. The newest one for a version is in force. The plain fallback (labelled
boxes) is never recorded: it is worked out on each read and is the same on every laptop.

Every value is kept as text. This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES`
from here (tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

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
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")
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
SHOWS_LINE_PICTURE = "Picture from {time}"  # stand-in words (picks page)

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


# ---- the pieces other builders fill in (piece "core") -------------------------------------------

def validate_tree(tree, part_ids: list[str], frame: str) -> dict:
    """Piece "core". Return the cleaned tree (a dict block, see `BLOCKS`), or raise ProductDrawingError: only kit blocks and
    `BLOCK_KEYS`, only the types `FRAME_BLOCKS[frame]` allows, the caps (`TEXT_MAX`, `ITEMS_MAX`, `DEPTH_MAX`, `BLOCKS_MAX`,
    `TREE_BYTES_MAX`), every id in `part_ids` (the live top-level parts) on exactly one block's `part` and no block naming
    another id; the whole answer is refused, never partly kept."""
    raise NotImplementedError


def fallback_tree(frame: str, name: str, parts: list[dict]) -> dict:
    """Piece "core". The deterministic labelled-box tree for the product called `name` in `frame` from `parts` (the plan's
    parts in plan order, each `{"id","title","parent"}`): one block per top-level part with its `part` set, nested parts as
    `children` inside their parent; no model call, the same tree on every laptop."""
    raise NotImplementedError


def store_tree(copy, tree) -> str:
    """Piece "core". Keep a validated tree at `<copy>/drawings/<hash>.json` (compact JSON, add only; shared through
    `SHARED/drawings/` and re-checked on arrival) and return its sha256 hex."""
    raise NotImplementedError


def read_file(copy, name) -> tuple[bytes, str] | None:
    """Piece "core". `(bytes, "application/json")` of the stored drawing file called `name` (`<64 hex>.json`), or None when it
    is not here or fails its check."""
    raise NotImplementedError


def read(copy, data, person, version_id) -> dict:
    """Piece "core". The answer of `GET /api/product/drawing?version=<id>` (docs/product-drawing.md, "The read answer"):
    `{"version","shows","shows_line","from_version","frame","frames","tree","picture","regions","parts","sketch",
    "can_record","can_record_why"}`."""
    raise NotImplementedError


def record_picture_route(copy, data, person, body) -> dict:
    """Piece "core". The answer of `POST /api/product/drawing/picture` for `body` `{"version","picture","regions"}`: records the
    drawing with `record_drawing` as `person` and returns `{"drawing": id}`; raises `appwrites.WriteError(status, reason)`
    for a refusal."""
    raise NotImplementedError


def record_frame_route(copy, data, person, body) -> dict:
    """Piece "core". The answer of `POST /api/product/drawing/frame` for `body` `{"version","frame"}`: records a new drawing for
    the version with the same tree (or the fallback tree) under the new `frame` and returns `{"drawing": id}`; raises
    `appwrites.WriteError(status, reason)` for a refusal."""
    raise NotImplementedError
