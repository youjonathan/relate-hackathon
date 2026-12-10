"""The product drawn (docs/product-drawing.md): the drawing of the team's product beside the Product screen's text, one for
each signed version. This module is the contract every piece of the build shares: the kind and link names, the limits, the
SVG allow-list, the slip lines, the write of a drawing record, and the signatures of the functions the other pieces fill in.
A `ProductDrawing` is a helper's record, written through the running gatekeeper as the laptop's one helper identity after a
person's click or the assistant's finished sketch (`by` is the person), the way `pins.record_picture` writes a Picture.
Never a person's signature, never a passkey prompt. The newest one for a version is in force. The plain fallback (labelled
boxes) is never recorded: it is worked out on each read and is the same on every laptop.

Every value is kept as text. This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES`
from here (tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import json
import re
import secrets
from pathlib import Path

DRAWING = "ProductDrawing"
DRAWING_FIELDS = ("at", "by", "source", "hash", "ext", "regions")
SOURCES = ("sketch", "picture")
EXTS = {"sketch": ("svg",), "picture": ("png", "jpg")}
DIR_NAME = "drawings"            # `<copy>/drawings/<hash>.svg`, and `SHARED/drawings/` in the shared folder
MAX_SVG_BYTES = 200_000
REGIONS_MAX = 2000
BY_MAX = 100
HASH = re.compile(r"[0-9a-f]{64}")
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")
_EPS = 1e-9

# what a checked sketch may hold: shapes and text only. Everything not named here refuses the whole answer (script, style,
# foreignObject, image, use, a, any `on*` attribute, `href` and `xlink:href`, and any value holding `url(`)
SVG_ELEMENTS = ("svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan", "title")
SVG_ATTRIBUTES = (
    "xmlns", "viewBox", "width", "height", "preserveAspectRatio", "id", "class", "transform",   # the frame
    "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "d", "points",              # geometry
    "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap",
    "stroke-linejoin", "stroke-dasharray", "opacity",                                          # paint
    "font-family", "font-size", "font-weight", "font-style", "text-anchor", "dominant-baseline",
    "letter-spacing", "dx", "dy",                                                              # text
    "data-part")                                                                               # the part a region stands for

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
    `{"part","x","y","w","h"}` with fractions 0 to 1 inside the picture; a sketch's is the sorted list of part ids."""
    from . import pins
    if isinstance(regions, str):
        try:
            regions = json.loads(regions)
        except ValueError:
            raise ProductDrawingError("the regions are not JSON, so nothing was recorded") from None
    if not isinstance(regions, list):
        raise ProductDrawingError("the regions are not a list, so nothing was recorded")
    try:
        if source == "sketch":
            ids = sorted({pins._id(p, "part") for p in regions})
            if len(ids) != len(regions):
                raise ProductDrawingError("the sketch names a part twice, so nothing was recorded")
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


def record_drawing(copy, *, version, source, hash, ext, regions, by, picture=None) -> str:
    """Record the drawing of one signed version (the file is already stored: a sketch at `<copy>/drawings/<hash>.svg`, a
    picture at `<copy>/pictures/<hash>.<ext>` and recorded as a `Picture`): a `ProductDrawing` item `DRAWS` the `version`,
    and `DRAWN_ON` the `picture` (a Picture's id) when `source` is `picture`. `source` is `sketch` or `picture`, `hash` the
    sha256 hex of the file, `ext` `svg` for a sketch and `png` or `jpg` for a picture, `regions` as `_regions_text` takes it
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
    if source == "picture" and not picture:
        raise ProductDrawingError("a picture drawing needs the picture it is drawn on, so nothing was recorded")
    if source == "sketch" and picture:
        raise ProductDrawingError("a sketch is not drawn on a picture, so nothing was recorded")
    try:
        version = pins._id(version, "version")
        picture = pins._id(picture, "picture") if picture else None
        fields = {"by": pins._text(by, "name of who recorded it", BY_MAX), "source": source, "hash": hash, "ext": ext,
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

def validate_svg(text: str, part_ids: list[str]) -> str:
    """Piece "core". Return the cleaned SVG text of a sketch, or raise ProductDrawingError: only `SVG_ELEMENTS` and
    `SVG_ATTRIBUTES`, at most `MAX_SVG_BYTES`, every id in `part_ids` (the live top-level parts) tagged by exactly one
    `data-part` region and no region naming another id; the whole answer is refused, never partly kept."""
    raise NotImplementedError


def fallback_svg(name: str, parts: list[dict]) -> str:
    """Piece "core". The deterministic labelled-box drawing of the product called `name` from `parts` (the plan's parts in
    plan order, each `{"id","title","parent"}`): nested parts inside their parent, each top-level part one `data-part`
    region; no model call, the same text on every laptop."""
    raise NotImplementedError


def store_svg(copy, text) -> str:
    """Piece "core". Keep a validated sketch at `<copy>/drawings/<hash>.svg` (add only; shared through `SHARED/drawings/`
    and re-checked on arrival) and return its sha256 hex."""
    raise NotImplementedError


def read_file(copy, name) -> tuple[bytes, str] | None:
    """Piece "core". `(bytes, content type)` of the stored drawing file called `name` (`<64 hex>.svg`), or None when it is
    not here or fails its check."""
    raise NotImplementedError


def read(copy, data, person, version_id) -> dict:
    """Piece "core". The answer of `GET /api/product/drawing?version=<id>` (docs/product-drawing.md, "The read answer"):
    `{"version","source","from_version","svg","picture","regions","parts","sketch","can_record","can_record_why"}`."""
    raise NotImplementedError


def record_picture_route(copy, data, person, body) -> dict:
    """Piece "core". The answer of `POST /api/product/drawing/picture` for `body` `{"version","picture","regions"}`: records the
    drawing with `record_drawing` as `person` and returns `{"drawing": id}`; raises `appwrites.WriteError(status, reason)`
    for a refusal."""
    raise NotImplementedError
