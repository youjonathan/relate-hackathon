"""The live frame's page server routes (src/gatekeeper/liveroutes.py, docs/product-live.md, "The routes and the part overlay"): every route switched off and
on, the Origin and person rules, the read's `shows` and `shows_line` for a running product, a picture, a capture, a drawing and a
product that cannot run here, the frame family rule, the measure started by a read and by a write, and the picture's headers.
The runner is a fake (the finding and the running are `productlive.py`'s own tests), the browser is a fake shot runner and the
assistant is `tests/live_standin.py`."""

import json
import threading

import pytest
from live_standin import StandIn
from test_pagedata import make_copy
from test_pins_routes import Page
from test_product_drawing_core import add_graph
from test_always_on import wait_for  # noqa: F401  (waits for a thing a thread does)

from gatekeeper import drawingroutes, liveroutes, livemeasure, productdrawing, productlive

V = "version-2"
OLD = "/api/product/live"
GETS = (f"{OLD}?version={V}", f"{OLD}/picture.png")
POSTS = (("/api/product/live/run", {}), ("/api/product/live/stop", {}), ("/api/product/live/touch", {}),
         ("/api/product/live/measure", {"version": V}))
FAKE_KEY = "sk-ant-api03-" + "q" * 40
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (1280).to_bytes(4, "big") + (800).to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"x" * 20
SINCE = "2026-12-10T20:00:00Z"


def found(kind="website", how="command", native=False, missing="", name="clip"):
    return productlive.Found(kind=kind, how=how, argv=("npm", "start"), static_dir="", build=(), subdir="",
                             source="package.json script start", name=name, native_bridge=native, missing=missing)


class FakeRunner:
    """What `productlive.LiveRunner` answers, with the calls kept."""

    def __init__(self, found=None, running=False, url="http://127.0.0.1:5173/", since=SINCE, fail=""):
        self._found, self.fail, self.calls, self.fresh = found, fail, [], []
        self._state = {"running": running, "starting": False, "url": url if running else None, "error": "", "elsewhere": False,
                       "since": since if running else None}
        self.url, self.since = url, since

    def found(self, fresh=False):
        self.fresh.append(fresh)
        return self._found

    def state(self):
        return dict(self._state)

    def run_now(self, since=None):
        self._state.update(running=True, url=self.url, since=since or self.since)

    def start(self):
        self.calls.append("start")
        if self.fail:
            raise productlive.LiveError(self.fail)
        self.run_now()
        return self.state()

    def stop(self, why=""):
        self.calls.append(("stop", why))
        self._state.update(running=False, url=None, since=None)

    def touch(self):
        self.calls.append("touch")

    def close(self):
        self.calls.append("close")


@pytest.fixture
def copy(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_PRODUCT_LIVE_DIR", str(tmp_path / "liveroot"))
    return make_copy(tmp_path / "copy")


def demo(copy):
    """A demo of the example's idea whose steps quote what a page shows, and the parts they show."""
    add_graph(copy, [("Demo", "demo-laptop-d1", {"at": "2026-11-28T12:00:00Z", "deadline": "", "order": "[]"}),
                     ("DemoStep", "demostep-laptop-s1", {"title": 'Tap "History" to see what you copied'}),
                     ("DemoStep", "demostep-laptop-s2", {"title": 'Nothing quoted here'})],
              [("OF", "demo-laptop-d1", "Demo", "clipboard-app", "Idea"),
               ("STEP_OF", "demostep-laptop-s1", "DemoStep", "demo-laptop-d1", "Demo"),
               ("STEP_OF", "demostep-laptop-s2", "DemoStep", "demo-laptop-d1", "Demo"),
               ("SHOWS", "demostep-laptop-s1", "DemoStep", "history", "Choice"),
               ("SHOWS", "demostep-laptop-s2", "DemoStep", "pins", "Choice")])


def live_page(copy, monkeypatch, runner=None, person="jonathan"):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn,product_live")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    page = Page(copy, person=person)
    page.server.live.runner = runner or FakeRunner()
    page.live = page.server.live
    return page


@pytest.fixture
def page(copy, monkeypatch):
    p = live_page(copy, monkeypatch)
    yield p
    p.stop()


def read(page, version=V):
    status, _, body = page.request("GET", f"{OLD}?version={version}")
    assert status == 200, body
    return body


def shot_of(elements, seen=None, gate=None):
    def shot(address, size, out_dir):
        if seen is not None:
            seen.append((address, size))
        if gate is not None:
            gate.wait(10)
        (out_dir / "shot.png").write_bytes(PNG)
        return [dict(e) for e in elements]
    return shot


def el(text, x, y, w, h, role="link"):
    return {"text": text, "role": role, "name": text, "x": x, "y": y, "w": w, "h": h}


def measured(page):
    """Join the measure thread the page's routes started."""
    page.live.measurer.join()


# ---- off ---------------------------------------------------------------------------------------

def test_switched_off_every_live_address_answers_like_an_unknown_one(copy, product_live_off, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn")   # the drawing is on; only the live frame is off
    page = Page(copy)
    try:
        for path in (*GETS, f"{OLD}/term"):
            want = page.request("GET", "/api/nothing-here" + path[4:])
            got = page.request("GET", path)
            assert got[0] == 404 and got[0] == want[0] and got[2] == want[2], path
        for path, body in POSTS:
            want = page.request("POST", "/api/nothing-here" + path[4:], body)
            got = page.request("POST", path, body)
            assert got[0] == 405 and got[0] == want[0] and got[2] == want[2], path
    finally:
        page.stop()


def test_the_live_frame_needs_the_drawing_switch_too(copy, monkeypatch, product_drawn_off):   # the shipped file has product_drawn on
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_live")
    page = Page(copy)
    try:
        assert page.request("GET", GETS[0])[0] == 404 and page.request("POST", *POSTS[0])[0] == 405
    finally:
        page.stop()


# ---- the write rules -----------------------------------------------------------------------------

def test_a_write_needs_the_pages_own_origin(page):
    for path, body in POSTS:
        assert page.request("POST", path, body, origin=False)[0] == 403
        assert page.request("POST", path, body, headers={"Origin": "http://localhost:1"})[0] == 403
    assert page.live.runner.calls == []


def test_a_page_with_no_person_refuses_every_write_and_still_reads(copy, monkeypatch):
    page = live_page(copy, monkeypatch, person=None)
    try:
        for path, body in POSTS:
            status, _, answer = page.request("POST", path, body)
            assert status == 503 and answer == {"ok": False, "reason": drawingroutes.NO_PERSON}, path
        assert page.live.runner.calls == [] and read(page)["found"] is None
    finally:
        page.stop()


def test_a_write_body_must_be_what_the_route_takes(page):
    assert page.request("POST", "/api/product/live/run", {"x": 1})[0] == 400
    assert page.request("POST", "/api/product/live/stop", {"x": 1})[0] == 400
    assert page.request("POST", "/api/product/live/touch", {"version": V})[0] == 400
    for body in ({}, {"version": 5}, {"version": "../x"}, {"version": V, "x": 1}):
        status, _, answer = page.request("POST", "/api/product/live/measure", body)
        assert status == 400 and answer["ok"] is False and answer["reason"], body
    assert page.request("POST", "/api/product/live/run", b"[1]", headers={"Content-Type": "application/json"})[0] == 400
    assert page.live.runner.calls == []


def test_the_writes_call_the_runner_and_answer_its_state(page):
    runner = page.live.runner
    runner._found = found()
    status, _, answer = page.request("POST", "/api/product/live/run", {})
    assert status == 200 and answer["ok"] is True and answer["running"] is True and answer["url"] == runner.url
    assert page.request("POST", "/api/product/live/touch", {})[2] == {"ok": True}
    assert page.request("POST", "/api/product/live/stop", {})[2] == {"ok": True}
    assert runner.calls == ["start", "touch", ("stop", "stopped")] and runner.state()["running"] is False


def test_run_asks_for_a_fresh_find(page):
    runner = page.live.runner
    runner._found = found()
    runner.fresh.clear()
    assert page.request("POST", "/api/product/live/run", {})[0] == 200
    assert runner.fresh and all(runner.fresh)


def test_run_is_refused_with_a_plain_reason_when_there_is_nothing_to_run(page):
    runner = page.live.runner
    status, _, answer = page.request("POST", "/api/product/live/run", {})
    assert status == 409 and answer == {"ok": False, "reason": liveroutes.NO_PRODUCT}
    runner._found = found(kind="phone-web", missing="the Flutter SDK isn't installed on this laptop")
    status, _, answer = page.request("POST", "/api/product/live/run", {})
    assert status == 409 and answer["reason"] == liveroutes.CANNOT_RUN + "the Flutter SDK isn't installed on this laptop"
    runner._found, runner.fail = found(), "the project's port is taken"
    status, _, answer = page.request("POST", "/api/product/live/run", {})
    assert status == 409 and answer == {"ok": False, "reason": "the project's port is taken"}
    assert runner.calls == ["start"]   # the first two never reached the runner


# ---- the read ----------------------------------------------------------------------------------

def test_the_read_needs_a_version_and_knows_it(page):
    for path in (OLD, f"{OLD}?version=", f"{OLD}?version=../etc", f"{OLD}?version={'a' * 80}"):
        status, _, answer = page.request("GET", path)
        assert status == 400 and answer == {"ok": False, "reason": drawingroutes.NO_VERSION}, path
    status, _, answer = page.request("GET", f"{OLD}?version=version-nope")
    assert status == 404 and answer["ok"] is False


def test_nothing_found_shows_the_drawing(page):
    got = read(page)
    assert got["found"] is None and got["running"] is False and got["needs_click"] is False
    assert (got["shows"], got["shows_line"]) == ("drawn", "Drawn from the plan")
    assert got["picture"] is None and got["capture"] is None and got["regions"] == [] and got["not_placed"] == []
    assert got["measure"] == "none" and got["frame"] in productdrawing.ALL_FRAMES
    assert got["token"] == page.server.live_token and len(got["token"]) > 20 and got["error"] == "" and got["elsewhere"] is False
    json.dumps(got)


@pytest.mark.parametrize("kind,how,shows,line,frame,size", [
    ("website", "command", "live-website", "Live: website", "browser", {"w": 1280, "h": 800}),
    ("website", "static", "live-website", "Live: website", "browser", {"w": 1280, "h": 800}),
    ("phone-web", "command", "live-phone-web", "Live: phone app's web build", "phone", {"w": 393, "h": 852}),
    ("desktop-web", "static", "live-desktop-web", "Live: desktop app's page", "desktop", {"w": 1200, "h": 750}),
    ("cli", "tool", "live-cli", "Live: command-line tool", "terminal", {"w": 0, "h": 0}),
])
def test_a_running_product_shows_live_with_its_own_line_frame_and_size(page, kind, how, shows, line, frame, size):
    page.live.runner._found = found(kind=kind, how=how)
    page.live.runner.run_now()
    page.live.measure_with = {"shot": shot_of([]), "ready": lambda: False}
    got = read(page)
    assert (got["shows"], got["shows_line"], got["frame"], got["size"]) == (shows, line, frame, size)
    assert got["running"] is True and got["url"] == page.live.runner.url and got["needs_click"] is (how != "static")
    assert got["found"] == {"kind": kind, "how": how, "source": "package.json script start", "name": "clip", "frame": frame,
                            "native_bridge": False, "missing": ""}


def test_a_native_bridge_changes_the_line(page):
    page.live.runner._found = found(kind="desktop-web", native=True)
    page.live.runner.run_now()
    page.live.measure_with = {"shot": shot_of([]), "ready": lambda: False}
    got = read(page)
    assert got["shows"] == "live-desktop-web" and got["shows_line"] == productlive.NATIVE_LINE and got["found"]["native_bridge"] is True


@pytest.mark.parametrize("kind,drawn,want", [
    ("phone-web", "phone", "phone"), ("phone-web", "android", "android"), ("phone-web", "tablet", "tablet"),
    ("phone-web", "browser", "phone"), ("phone-web", "desktop", "phone"), ("phone-web", "diagram", "phone"),
    ("desktop-web", "desktop", "desktop"), ("desktop-web", "windows", "windows"), ("desktop-web", "tablet", "desktop"),
    ("desktop-web", "phone", "desktop"), ("website", "phone", "browser"), ("website", "tablet", "browser"),
    ("cli", "windows", "terminal"),
])
def test_the_drawings_frame_is_kept_only_in_the_same_family(page, monkeypatch, kind, drawn, want):
    monkeypatch.setattr(page.live, "_drawing", lambda version: {"frame": drawn})
    page.live.runner._found = found(kind=kind, how="static")
    got = read(page)
    assert got["frame"] == want and got["found"]["frame"] == want
    assert got["size"] == {k: v for k, v in zip("wh", productlive.SIZES.get(want, (0, 0)))}


def test_the_family_rule_with_a_real_drawing_in_the_graph(copy, monkeypatch):
    tree = productdrawing.fallback_tree("tablet", "Clipboard", [{"id": i, "title": i.title(), "parent": None} for i in
                                                                  ("groundwork", "history", "keyboard-row", "laptop-link", "pins")])
    from test_product_drawing_core import draw
    draw(copy, 1, V, tree, frame="tablet")
    page = live_page(copy, monkeypatch, FakeRunner(found(kind="phone-web", how="static")))
    try:
        got = read(page)
        assert got["frame"] == "tablet" and got["size"] == {"w": 820, "h": 1180}
        page.live.runner._found = None   # nothing found: the screen draws the drawing, in the drawing's own frame
        got = read(page)
        assert got["found"] is None and got["frame"] == "tablet" and got["shows"] == "drawn"
    finally:
        page.stop()


def test_the_read_is_cheap_it_reads_the_drawing_once_in_a_few_seconds(page, monkeypatch):
    calls = []
    real = productdrawing.read
    monkeypatch.setattr(productdrawing, "read", lambda *a: calls.append(a) or real(*a))
    page.live.runner._found = found(kind="phone-web", how="static")
    for _ in range(12):
        read(page)
    assert len(calls) == 1 and page.live.runner.calls == []


# ---- a picture, a capture, a product that cannot run -------------------------------------------

def a_measure(page, frame="browser", version=V, elements=(), steps=()):
    """A finished measure on this laptop, as `livemeasure` writes it."""
    w, h = productlive.SIZES[frame]
    parts = [{"id": "history", "title": "History", "description": ""}, {"id": "pins", "title": "Pins", "description": ""}]
    st = [{"id": "s", "text": 'Tap "History"', "parts": ["history"]}] if steps else []
    return livemeasure.measure(productlive.state_dir(page.live.copy), {"version": version, "frame": frame, "address": "http://127.0.0.1:1/",
                                                                        "size": (w, h), "parts": parts, "steps": st},
                               shot=shot_of(elements or [el("History", 0, 80, 1280, 80)]), ready=lambda: False,
                               now=lambda: "2026-12-10T19:30:00Z")


def test_a_product_that_is_not_running_shows_its_last_picture(page):
    page.live.runner._found = found()
    a_measure(page, steps=True)
    got = read(page)
    assert (got["shows"], got["shows_line"]) == ("picture", "") and got["running"] is False
    assert got["picture"] == {"url": "/api/product/live/picture.png", "at": "2026-12-10T19:30:00Z", "width": 1280, "height": 800}
    assert got["regions"] == [{"part": "history", "x": 0.0, "y": 0.1, "w": 1.0, "h": 0.1, "by": "step"}]
    assert got["not_placed"] == ["pins"] and got["measure"] == "done"
    other = read(page, "version-1")   # the picture belongs to the product; the boxes to the version they were measured for
    assert other["shows"] == "picture" and other["regions"] == [] and other["measure"] == "none"


def test_a_picture_of_another_frame_is_not_shown(page):
    page.live.runner._found = found(kind="phone-web")
    a_measure(page, frame="tablet")
    got = read(page)
    assert got["frame"] == "phone" and got["shows"] == "drawn" and got["picture"] is None and got["regions"] == []


def test_a_failed_measure_is_told_and_shows_no_picture(page):
    page.live.runner._found = found()
    livemeasure.measure(productlive.state_dir(page.live.copy), {"version": V, "frame": "browser", "address": "x", "size": (1280, 800),
                                                                 "parts": [], "steps": []}, shot=shot_of([], ), ready=lambda: False,
                        now=lambda: "2026-12-10T19:30:00Z")
    (productlive.state_dir(page.live.copy) / "picture.png").unlink()
    got = read(page)
    assert got["measure"] == "done" and got["regions"] == []   # an empty page measured fine
    def broken(address, size, out_dir):
        raise livemeasure.MeasureError("the browser could not open the page")
    livemeasure.measure(productlive.state_dir(page.live.copy), {"version": V, "frame": "browser", "address": "x", "size": (1280, 800),
                                                                 "parts": [], "steps": []}, shot=broken)
    got = read(page)
    assert got["measure"] == "failed" and got["picture"] is None and got["shows"] == "drawn"


def test_the_picture_is_served_with_its_headers_and_404_when_there_is_none(page):
    status, headers, body = page.request("GET", f"{OLD}/picture.png")
    assert status == 404 and body["ok"] is False
    a_measure(page)
    status, headers, body = page.request("GET", f"{OLD}/picture.png")
    assert status == 200 and body == PNG
    assert headers["Content-Type"] == "image/png" and headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["Content-Length"] == str(len(PNG))


def test_a_tools_last_run_shows_as_a_capture_and_a_broken_file_is_none(page):
    page.live.runner._found = found(kind="cli", how="tool")
    assert read(page)["capture"] is None
    path = productlive.state_dir(page.live.copy) / "cli-capture.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": "2026-12-10T18:00:00Z", "line": "--help", "output": "usage: clip\n"}), encoding="utf-8")
    got = read(page)
    assert (got["shows"], got["shows_line"]) == ("picture", "") and got["running"] is False
    assert got["capture"] == {"at": "2026-12-10T18:00:00Z", "line": "--help", "output": "usage: clip\n"} and got["picture"] is None
    assert got["frame"] == "terminal" and got["size"] == {"w": 0, "h": 0} and got["measure"] == "none"
    path.write_text(json.dumps({"at": "2026-12-10T18:00:00Z", "line": 5}), encoding="utf-8")
    assert read(page)["capture"] is None and read(page)["shows"] == "drawn"
    path.write_text("{not json", encoding="utf-8")
    assert read(page)["capture"] is None
    page.live.runner._found = found(kind="website")   # a website has no capture, whatever file is there
    path.write_text(json.dumps({"at": "2026-12-10T18:00:00Z", "line": "", "output": ""}), encoding="utf-8")
    assert read(page)["capture"] is None


def test_a_running_tool_is_live_and_keeps_its_capture_beside_it(page):
    page.live.runner._found = found(kind="cli", how="tool")
    page.live.runner.run_now()
    got = read(page)
    assert got["shows"] == "live-cli" and got["running"] is True and got["needs_click"] is True and got["measure"] == "none"


def test_a_product_that_cannot_run_here_shows_a_picture_or_the_drawing(page):
    why = "the Flutter SDK isn't installed on this laptop"
    page.live.runner._found = found(kind="phone-web", how="static", missing=why)
    got = read(page)
    assert got["found"]["missing"] == why and got["running"] is False and (got["shows"], got["shows_line"]) == ("drawn", "Drawn from the plan")
    a_measure(page, frame="phone")
    got = read(page)
    assert got["shows"] == "picture" and got["picture"]["width"] == 1280 and got["found"]["missing"] == why


def test_the_runners_own_state_is_passed_through(page):
    runner = page.live.runner
    runner._found = found()
    runner._state.update(starting=True, error="the start command stopped", elsewhere=True)
    got = read(page)
    assert (got["starting"], got["error"], got["elsewhere"], got["running"], got["url"]) == (True, "the start command stopped", True, False, None)


# ---- the measure -------------------------------------------------------------------------------

ELEMENTS = [el("Clipboard", 0, 10, 1280, 40, "heading"), el("History", 0, 100, 640, 80), el("Keyboard row", 0, 700, 1280, 100, "region")]


def test_a_running_web_product_is_measured_once_for_its_run(copy, monkeypatch):
    demo(copy)
    page = live_page(copy, monkeypatch, FakeRunner(found(), running=True))
    seen = []
    page.live.measure_with = {"shot": shot_of(ELEMENTS, seen), "ready": lambda: False, "now": lambda: "2026-12-10T20:30:00Z"}
    try:
        first = read(page)
        assert first["shows"] == "live-website" and first["measure"] in ("measuring", "done")
        measured(page)
        for _ in range(5):
            got = read(page)
        assert got["measure"] == "done" and len(seen) == 1 and seen[0] == ("http://127.0.0.1:5173/", (1280, 800))
        by = {r["part"]: r for r in got["regions"]}
        assert by["history"] == {"part": "history", "x": 0.0, "y": 0.125, "w": 0.5, "h": 0.1, "by": "step"}
        # only top-level IN IT parts, no assistant here; groundwork is an underneath part (productdrawing.is_underneath), so it is never measured
        assert got["not_placed"] == ["keyboard-row", "laptop-link", "pins"]
        assert got["picture"]["width"] == 1280 and got["regions"] == [by["history"]]
        page.live.runner.run_now(since="2026-12-10T21:00:00Z")   # a new run is measured again
        read(page)
        measured(page)
        assert len(seen) == 2 and read(page)["measure"] == "done"
        read(page, "version-1")   # another version of the product is measured for itself
        measured(page)
        assert len(seen) == 3
    finally:
        page.stop()


def test_a_tool_and_a_product_that_is_not_running_are_never_measured(copy, monkeypatch):
    page = live_page(copy, monkeypatch, FakeRunner(found(kind="cli", how="tool"), running=True))
    seen = []
    page.live.measure_with = {"shot": shot_of(ELEMENTS, seen), "ready": lambda: False}
    try:
        read(page)
        page.live.runner._found = found()
        page.live.runner.stop()
        read(page)
        measured(page)
        assert seen == [] and read(page)["measure"] == "none"
    finally:
        page.stop()


def test_the_measure_write_starts_a_fresh_one_and_a_second_while_one_runs_just_answers(copy, monkeypatch):
    demo(copy)
    page = live_page(copy, monkeypatch, FakeRunner(found(kind="phone-web", how="static"), running=True))
    seen, gate = [], threading.Event()
    page.live.measure_with = {"shot": shot_of(ELEMENTS, seen, gate), "ready": lambda: False}
    try:
        status, _, answer = page.request("POST", "/api/product/live/measure", {"version": V})
        assert status == 200 and answer == {"ok": True, "measure": "measuring"}
        assert read(page)["measure"] == "measuring"
        assert page.request("POST", "/api/product/live/measure", {"version": V})[2] == {"ok": True, "measure": "measuring"}
        wait_for(lambda: len(seen) == 1, "the shot")
        gate.set()
        measured(page)
        assert len(seen) == 1 and seen[0][1] == (393, 852)
        got = read(page)
        assert got["measure"] == "done" and got["frame"] == "phone" and [r["part"] for r in got["regions"]] == ["history"]
        assert page.request("POST", "/api/product/live/measure", {"version": V})[0] == 200   # a fresh one, though this run is measured
        measured(page)
        assert len(seen) == 2
    finally:
        gate.set()
        page.stop()


def test_the_measure_write_refusals(page):
    path = "/api/product/live/measure"
    status, _, answer = page.request("POST", path, {"version": V})
    assert status == 409 and answer == {"ok": False, "reason": liveroutes.NOT_WEB}
    page.live.runner._found = found(kind="cli", how="tool")
    assert page.request("POST", path, {"version": V})[2]["reason"] == liveroutes.NOT_WEB
    page.live.runner._found = found()
    status, _, answer = page.request("POST", path, {"version": V})
    assert status == 409 and answer == {"ok": False, "reason": liveroutes.NOT_RUNNING}
    page.live.runner.run_now()
    status, _, answer = page.request("POST", path, {"version": "version-nope"})
    assert status == 404 and answer["ok"] is False
    assert page.live.measurer.running() is False


@pytest.fixture
def standin(monkeypatch):
    s = StandIn()
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    yield s
    s.close()


def test_the_assistant_places_the_rest_through_the_stand_in(copy, monkeypatch, standin):
    demo(copy)
    page = live_page(copy, monkeypatch, FakeRunner(found(), running=True))
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    page.live.measure_with = {"shot": shot_of(ELEMENTS)}
    try:
        read(page)
        measured(page)
        got = read(page)
        by = {r["part"]: r["by"] for r in got["regions"]}
        assert by == {"history": "step", "keyboard-row": "assistant"} and standin.calls == 1
        assert got["not_placed"] == ["laptop-link", "pins"]   # groundwork is an underneath part: never measured
        content = standin.seen[0][2]["messages"][0]["content"]
        assert 'Tap "History"' not in content and "PNG" not in content   # no step words, no picture: parts and elements only
        standin.reply = {"placements": [{"part": "pins", "element": 99}]}   # refused whole: the exact box stays, nothing else
        assert page.request("POST", "/api/product/live/measure", {"version": V})[0] == 200
        measured(page)
        got = read(page)
        assert [(r["part"], r["by"]) for r in got["regions"]] == [("history", "step")] and standin.calls == 2
    finally:
        page.stop()


def test_closing_the_page_server_closes_the_runner(copy, monkeypatch):
    page = live_page(copy, monkeypatch)
    runner = page.live.runner
    page.stop()
    assert "close" in runner.calls


def test_a_static_product_with_a_build_step_waits_for_a_click(page):
    import dataclasses
    runner = page.live.runner
    runner._found = dataclasses.replace(found(kind="phone-web", how="static"), static_dir="build/web", build=("flutter", "build", "web"))
    assert read(page)["needs_click"] is True      # `flutter build web` runs team code
    runner._found = dataclasses.replace(found(kind="phone-web", how="static"), static_dir="dist")
    assert read(page)["needs_click"] is False     # a built folder served as it is shows at once
