"""A picture of a page running on this laptop (docs/pins.md, `POST /api/pins/capture`): the person types the address of
the team's running page, a headless browser takes one picture of it (`pinshot.py`, a standalone script run under a
Python that has Playwright, the way `video/film_page.py` is), the picture is stored and recorded as a Picture with the
source `capture`. A page that needs a sign-in is pictured as whatever it shows, the sign-in page.

The capture runs on a background thread; `start` answers its id at once and `status` answers how it is going. One capture
runs at a time per copy; a finished status is kept in memory for an hour."""

import secrets
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

from .appwrites import WriteError

SHOT = Path(__file__).resolve().parent / "pinshot.py"
LIMIT = 60                 # seconds the browser may take
KEEP = 3600                # seconds a finished status is kept
LOOPBACK = ("localhost", "127.0.0.1", "::1")
# stand-in words (picks page)
BAD_BODY = "the capture needs an address, and may name a part and a step"
BAD_ADDRESS = "only the address of a page running on this laptop can be pictured (localhost, 127.0.0.1 or [::1], http or https)"
BUSY = "a picture is being taken already; wait for it to finish"
NOT_FOUND = "the picture of the page could not be stored"

_lock = threading.Lock()
_state: dict[str, dict] = {}   # capture id -> {"copy", "state", "picture"?, "why"?, "ended"?}


def _address(value) -> str:
    from .pins import ADDRESS_MAX
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > ADDRESS_MAX:
        raise WriteError(400, BAD_BODY)
    address = value.strip()
    try:
        parts = urllib.parse.urlsplit(address)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise WriteError(400, BAD_ADDRESS) from None
    if (parts.scheme not in ("http", "https") or parts.username is not None or parts.password is not None or not host
            or not (host in LOOPBACK or host.endswith(".localhost"))):
        raise WriteError(400, BAD_ADDRESS)
    return address


def _optional_id(body: dict, key: str):
    from .schema import ITEM_ID
    value = body.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not ITEM_ID.fullmatch(value):
        raise WriteError(400, BAD_BODY)
    return value


def _forget_old(now: float) -> None:
    for key in [k for k, v in _state.items() if v.get("ended") and now - v["ended"] > KEEP]:
        del _state[key]


def start(copy_dir, data, person: str, project: str | None, body: dict) -> dict:
    """`POST /api/pins/capture`: check the body, start the capture on a thread and answer `{"id"}`."""
    if not isinstance(body, dict) or not set(body) <= {"address", "part", "step"}:
        raise WriteError(400, BAD_BODY)
    address = _address(body.get("address"))
    part, step = _optional_id(body, "part"), _optional_id(body, "step")
    copy = str(copy_dir)
    now = time.monotonic()
    with _lock:
        _forget_old(now)
        if any(v["copy"] == copy and v["state"] == "running" for v in _state.values()):
            raise WriteError(409, BUSY)
        capture_id = "capture-" + secrets.token_hex(8)
        _state[capture_id] = {"copy": copy, "state": "running"}
    threading.Thread(target=_work, args=(capture_id, copy_dir, person, address, part, step), daemon=True).start()
    return {"id": capture_id}


def status(copy_dir, capture_id: str) -> dict | None:
    """`GET /api/pins/capture/<id>`: `{"state": "running|done|failed", "picture"?, "why"?}`, or None for an id not known."""
    with _lock:
        _forget_old(time.monotonic())
        found = _state.get(capture_id)
        if found is None or found["copy"] != str(copy_dir):
            return None
        return {k: v for k, v in found.items() if k in ("state", "picture", "why")}


def _finish(capture_id: str, **fields) -> None:
    with _lock:
        _state[capture_id].update(fields, ended=time.monotonic())


def _work(capture_id: str, copy_dir, person: str, address: str, part, step) -> None:
    from . import pictures, pins
    from .video import templates
    try:
        with tempfile.TemporaryDirectory(prefix="pin-capture-") as tmp:
            out = Path(tmp) / "page.png"
            templates.run_script(SHOT, ["--address", address, "--out", str(out)], LIMIT, "take a picture of the page")
            try:
                png = out.read_bytes()
            except OSError:
                raise pins.PinsError("the browser saved no picture") from None
        if not png or len(png) > pins.MAX_PICTURE_BYTES:
            raise pins.PinsError("the picture of the page is empty or over 5 MB")
        stored = pictures.store_bytes(copy_dir, png)
        picture = pins.record_picture(copy_dir, hash=stored["hash"], ext=stored["ext"], width=stored["width"],
                                      height=stored["height"], source="capture", by=person, step=step, part=part,
                                      address=address)
        _finish(capture_id, state="done", picture=picture)
    except Exception as e:   # one plain line for the person; the thread never raises
        why = str(e).strip().splitlines()[0] if str(e).strip() else NOT_FOUND
        _finish(capture_id, state="failed", why=why)
