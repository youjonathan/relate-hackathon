"""The page server's live frame routes (docs/product-live.md, "The routes and the part overlay"): the live read, the run, stop, touch and measure writes and
the last picture. Only with the switches `product_live` and `product_drawn` on: `pageserver.py` hands over these paths only
then, and with them off they answer exactly as an address the server does not know (GET 404, POST 405).

The read is polled every few seconds by the Product screen, so it stays cheap: what was found comes from the runner, which
looks at git's HEAD and the manifest files again at most every ten seconds (`productlive.KEY_SECONDS`) and not under its lock;
the rest is a few small files on this laptop and a drawing read that is kept for a few seconds. A refusal is a `WriteError` (its status and plain reason) or, for a write,
`(status, {"ok": False, "reason"})`."""

import json
import time
from pathlib import Path

from . import demo, demostate, drawingroutes, livemeasure, productdrawing, productlive, productsketch
from .appwrites import WriteError
from .schema import ITEM_ID

PICTURE_HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"))
POSTS = {"/api/product/live/run": "run", "/api/product/live/stop": "stop", "/api/product/live/touch": "touch",
         "/api/product/live/measure": "measure"}
PICTURE_URL = "/api/product/live/picture.png"
FAMILY = {"phone-web": ("phone", "android", "tablet"), "desktop-web": ("desktop", "windows")}   # the frames a drawing may keep
WEB_KINDS = ("website", "phone-web", "desktop-web")
FRAME_TTL = 5.0           # seconds a version's drawing frame is kept between reads
CAPTURE_BYTES = 2_000_000
BAD_BODY = "the details are not in the form expected"   # stand-in words (picks page)
NO_PRODUCT = "there is no product here to run"   # stand-in words (picks page)
NOT_RUNNING = "the product is not running, so there is nothing to measure"   # stand-in words (picks page)
NOT_WEB = "only a product that runs as a web page is measured"   # stand-in words (picks page)
NO_PICTURE = "there is no picture of the product yet"   # stand-in words (picks page)
CANNOT_RUN = "this product cannot run here: "   # stand-in words (picks page)


def match_get(path: str):
    """`(name, argument)` of a live GET address, or None (the terminal's socket path is not one). Names: `read`, `picture`."""
    if path == "/api/product/live":
        return ("read", None)
    if path == PICTURE_URL:
        return ("picture", None)
    return None


def match_post(path: str):
    """`(name, argument)` of a live POST address, or None. Names: `run`, `stop`, `touch`, `measure`."""
    if path in POSTS:
        return (POSTS[path], None)
    return None


def _json_file(path: Path, cache: dict):
    """A small JSON file's content, kept while its modified time and size stay; None when it is missing or unreadable."""
    try:
        st = path.stat()
    except OSError:
        cache.pop(str(path), None)
        return None
    key = (st.st_mtime_ns, st.st_size)
    hit = cache.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    try:
        value = json.loads(path.read_text(encoding="utf-8")) if st.st_size <= CAPTURE_BYTES else None
    except (OSError, ValueError):
        value = None
    cache[str(path)] = (key, value)
    return value


class LiveRoutes:
    """What each live route does, for one copy and the one person (or None) of this page server."""

    def __init__(self, copy_dir, person, project, data, token):
        self.copy = copy_dir
        self.person = person
        self.project = project
        self.data = data
        self.token = token
        self.runner = productlive.LiveRunner(copy_dir, project)
        self.measurer = livemeasure.Measurer(productlive.state_dir(copy_dir))
        self.measure_with: dict = {}     # `shot`, `ask`, `ready`, `now` for `livemeasure.measure` (tests put fakes here)
        self._frames: dict[str, tuple[float, dict]] = {}   # version -> (when read, the drawing's frame and picture facts)
        self._files: dict = {}
        self._tried: set = set()         # (run's `since`, version, frame) of every measure started by a read
        self._png: dict = {}

    # ---- the read ------------------------------------------------------------------------------

    def _drawing(self, version: str) -> dict:
        """What slice 1's drawing read says about the version (its frame), kept for `FRAME_TTL` seconds."""
        now = time.monotonic()
        hit = self._frames.get(version)
        if hit and now - hit[0] < FRAME_TTL:
            return hit[1]
        got = productdrawing.read(self.copy, self.data, self.person, version)   # 404 (WriteError) for an id that is not a version
        kept = {"frame": got["frame"]}
        self._frames[version] = (now, kept)
        if len(self._frames) > 50:
            self._frames.pop(next(iter(self._frames)))
        return kept

    def _frame(self, found, drawn: str) -> str:
        """The live frame: the kind's own, but a drawing's frame of the same family (a tablet for a phone app's web build) is kept."""
        if found is None:
            return drawn
        own = productlive.FRAME_OF[found.kind]
        return drawn if drawn in FAMILY.get(found.kind, ()) else own

    def _picture(self, directory: Path) -> dict | None:
        path = directory / "picture.png"
        size = livemeasure.picture_size(path)
        measure = livemeasure.read_measure(directory)
        if size is None or measure is None or measure["state"] != "done":
            return None
        return {"url": PICTURE_URL, "at": measure["at"], "width": size[0], "height": size[1]}

    def _read(self, query: dict) -> dict:
        version = query.get("version")
        if not isinstance(version, str) or not ITEM_ID.fullmatch(version):
            raise WriteError(400, drawingroutes.NO_VERSION)
        drawn = self._drawing(version)["frame"]
        found = self.runner.found()
        state = self.runner.state()
        frame = self._frame(found, drawn)
        w, h = productlive.SIZES.get(frame, (0, 0))
        directory = productlive.state_dir(self.copy)
        running = bool(state.get("running"))
        web = found is not None and found.kind in WEB_KINDS
        measure = livemeasure.read_measure(directory) if web else None
        same = measure is not None and measure["frame"] == frame
        usable = same and measure["state"] == "done"
        picture = self._picture(directory) if web and usable else None
        capture = None
        if found is not None and found.kind == "cli":
            raw = _json_file(directory / "cli-capture.json", self._files)
            if isinstance(raw, dict) and all(isinstance(raw.get(k), str) for k in ("at", "line", "output")):
                capture = {k: raw[k] for k in ("at", "line", "output")}
        if running and found is not None:
            shows = productlive.SHOWS[found.kind]
            line = productlive.NATIVE_LINE if found.native_bridge else productlive.LINES[shows]
        elif picture or capture:
            shows, line = "picture", ""
        else:
            shows, line = "drawn", productdrawing.SHOWS_LINE_DRAWN
        mine = usable and measure["version"] == version
        measuring = self.measurer.running()
        if running and web and state.get("url") and not found.missing:
            self._maybe_measure(version, found, state, frame, measure if mine else None)
            measuring = self.measurer.running()
        return {
            "found": None if found is None else {"kind": found.kind, "how": found.how, "source": found.source, "name": found.name,
                                                 "frame": frame, "native_bridge": found.native_bridge, "missing": found.missing},
            "frame": frame, "size": {"w": w, "h": h},
            "running": running, "starting": bool(state.get("starting")), "url": state.get("url"), "error": state.get("error") or "",
            "elsewhere": bool(state.get("elsewhere")),
            # a click for everything that runs the team's code: a command, a tool, and a static product with a build step
            # (Flutter's `flutter build web`); only a built folder served as it is shows without one
            "needs_click": found is not None and (found.how != "static" or bool(found.build)),
            "shows": shows, "shows_line": line, "token": self.token,
            "picture": picture, "capture": capture,
            "regions": measure["regions"] if mine else [], "not_placed": measure["not_placed"] if mine else [],
            "measure": ("measuring" if measuring else "done" if mine else
                        "failed" if same and measure["state"] == "failed" and measure["version"] == version else "none"),
        }

    # ---- the measure ---------------------------------------------------------------------------

    def _job(self, version: str, frame: str, address: str) -> dict:
        """What one measure needs, read on the request's own thread: the version's top-level parts with their notes, and the
        current demo's steps. Raises `WriteError(404)` for an id that is not a version."""
        def ask():
            versions = {v["id"]: v for v in self.data._versions()}
            if version not in versions:
                raise WriteError(404, productdrawing.NOT_A_VERSION)
            parts = productsketch._parts_of(versions, self.data.conn, version)
            reader = demostate.Reader(self.data.conn)
            idea = versions[version]["idea_id"]
            demo_id = demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": idea})) if idea else None
            return parts, (reader(demostate.DEMO_STEPS, {"d": demo_id}) if demo_id else [])
        parts, rows = self.data._read(ask)
        steps: dict[str, dict] = {}
        for r in rows:
            step = steps.setdefault(r["id"], {"id": r["id"], "text": r["text"] or "", "parts": []})
            if r["part"]:
                step["parts"].append(r["part"])
        top = [p for p in parts if p["parent"] is None]
        return {"version": version, "frame": frame, "address": address, "size": productlive.SIZES[frame],
                "parts": top, "steps": list(steps.values())}

    def _start_measure(self, version: str, frame: str, address: str) -> None:
        self.measurer.start(self._job(version, frame, address), **self.measure_with)

    def _maybe_measure(self, version, found, state, frame, existing) -> None:
        """A web product is running: measure it once for this run and version, unless a measure of this run is there already."""
        key = (state.get("since"), version, frame)
        if key in self._tried or self.measurer.running() or frame not in productlive.SIZES:
            return
        if existing is not None and existing["at"] >= (state.get("since") or ""):
            return
        self._tried.add(key)
        try:
            self._start_measure(version, frame, state["url"])
        except Exception as e:   # a measure that cannot start never breaks the read
            print(f"live measure start failed: {type(e).__name__}", flush=True)

    # ---- the routes ----------------------------------------------------------------------------

    def get(self, name: str, argument, query: dict):
        """`(status, dict or bytes, content type or None)`."""
        if name == "read":
            return 200, self._read(query), None
        if name == "picture":
            path = productlive.state_dir(self.copy) / "picture.png"
            try:
                body = path.read_bytes() if path.stat().st_size <= livemeasure.PICTURE_MAX else None
            except OSError:
                body = None
            if not body:
                return 404, {"ok": False, "reason": NO_PICTURE}, None
            return 200, body, "image/png"
        return 404, {"ok": False, "reason": "not found"}, None   # stand-in words (picks page)

    def post(self, name: str, argument, body: dict):
        """`(status, answer)`."""
        allowed = {"measure": {"version"}}.get(name, set())
        if not isinstance(body, dict) or not set(body) <= allowed:
            return 400, {"ok": False, "reason": BAD_BODY}
        if name == "touch":
            self.runner.touch()
            return 200, {"ok": True}
        if name == "stop":
            self.runner.stop("stopped")
            return 200, {"ok": True}
        if name == "run":
            found = self.runner.found(fresh=True)   # Run never goes by a find result up to 10 seconds old
            if found is None:
                return 409, {"ok": False, "reason": NO_PRODUCT}
            if found.missing:
                return 409, {"ok": False, "reason": CANNOT_RUN + found.missing}
            try:
                state = self.runner.start()
            except productlive.LiveError as e:
                return 409, {"ok": False, "reason": str(e)}
            return 200, {"ok": True, **state}
        if name == "measure":
            return self._post_measure(body)
        return 404, {"ok": False, "reason": "not found"}   # stand-in words (picks page)

    def _post_measure(self, body: dict):
        version = body.get("version")
        if not isinstance(version, str) or not ITEM_ID.fullmatch(version):
            return 400, {"ok": False, "reason": BAD_BODY}
        found, state = self.runner.found(), self.runner.state()
        if found is None or found.kind not in WEB_KINDS:
            return 409, {"ok": False, "reason": NOT_WEB}
        if not state.get("running") or not state.get("url") or found.missing:
            return 409, {"ok": False, "reason": NOT_RUNNING}
        frame = self._frame(found, self._drawing(version)["frame"])
        if not self.measurer.running():
            self._tried.add((state.get("since"), version, frame))
            self._start_measure(version, frame, state["url"])
        return 200, {"ok": True, "measure": "measuring"}

    def close(self) -> None:
        self.runner.close()
        self.measurer.join(2.0)
