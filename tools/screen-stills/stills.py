"""Takes a still picture of each of the app's screens on the saved example, at the design's moment.

Run from the repo root:
    /opt/miniconda3/bin/python tools/screen-stills/stills.py OUT_DIR [--port N] [--browser PATH]

It plays demo/sessions/example into a new folder under $TMPDIR, serves the played copy with the
page server (--person jonathan) and takes 1440 x 900 pictures in headless Chromium (time zone UTC) of
Product, Product with a part pressed, a change's page, the Agents screen, Graph and Notes, 48 seconds after
Jonathan signed version 2 (matthew-codex-1 not yet heard). A second play that holds only version 1 gives
Product before the change. A third play holds every record (the event, signed at 10:58, the research from 11:01,
the demo story, 11:20 to 11:26, the marks, 11:28, and Jonathan's judgment, 11:29) and gives the Demo screen (demo.png), the Event screen's read view (event.png),
Product with the event's lines at its top (product-event.png) and New change's review of a drafted cut that
breaks a demo step (newchange-breaks.png); every page server it starts reads the demo, the event and the hours left against the
example's clock, 2026-11-28 11:30:00 UTC, except the research stills (and the decided still), which read 2026-12-11 18:00 UTC, 8 hours before the example event's deadline. It writes stills.log beside the pictures. Everything it starts is stopped
by process id, also on Ctrl-C (tools/screen-stills/README.md).
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

# Pace of the two plays (docs/replay.md; all times UTC). Records up to 11:01:30 are written at once;
# the first play then runs in real time to 11:02:48 and, after that, so slowly that no later record
# arrives while the pictures are taken. The second play stops at 11:01:30 in the same way.
PACE_AFTER = "instant until 11:01:30, 1x until 11:02:48, 0.0001x"
PACE_BEFORE = "instant until 11:01:30, 0.0001x"
PACE_ALL = "instant"
DEMO_CLOCK = "datetime(2026, 11, 28, 11, 30, tzinfo=timezone.utc)"   # the example's clock for the Demo screen (as ./try reads it)
RESEARCH_CLOCK = "datetime(2026, 12, 11, 18, 0, tzinfo=timezone.utc)"   # 8 hours before the example event's deadline (2026-12-12T02:00Z); the research stills and stills8.py serve at it
SERVE_AT_CLOCK = ("import sys; from datetime import datetime, timezone; from gatekeeper import demostate, pageserver; "
                  "demostate.utcnow = lambda: %s; sys.exit(pageserver.main(sys.argv[1:]))")   # a page server on one fixed clock (the app is not changed)
SESSION = "demo/sessions/example"
MOMENT = datetime.timedelta(hours=11, minutes=2, seconds=48)   # session time of the pictures, UTC
LIMIT = 90         # seconds any single wait may take
WIDTH, HEIGHT, SCALE = 1440, 900, 1   # the pictures' size in CSS px and Playwright's device_scale_factor; set once by apply_size (--size, --scale)
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL_PATH = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
REPO = os.getcwd()
LATE_HELPER = "matthew-codex-1"

children = []      # (name, Popen), stopped in the end
folders = []       # the tool's own temporary folders, deleted in the end
log_lines = []


class Failure(Exception):
    pass


def add_size_args(ap):
    """The two size flags every picture tool takes (talk-check and decided-check call this too)."""
    ap.add_argument("--size", default="%dx%d" % (WIDTH, HEIGHT), metavar="WxH",
                    help="the browser window in CSS px (default %dx%d)" % (WIDTH, HEIGHT))
    ap.add_argument("--scale", type=float, default=SCALE, metavar="N",
                    help="Playwright's device_scale_factor: a picture is the size times N px (default %d)" % SCALE)


def apply_size(args):
    """Sets WIDTH, HEIGHT and SCALE from the flags; a bad value stops the tool with one line."""
    global WIDTH, HEIGHT, SCALE
    m = re.fullmatch(r"(\d+)x(\d+)", args.size.strip().lower())
    if not m or int(m.group(1)) < 320 or int(m.group(2)) < 320 or not 0 < args.scale <= 4:
        sys.exit("--size must look like 1440x900 (each side 320 or more) and --scale must be above 0 and at most 4.")
    WIDTH, HEIGHT = int(m.group(1)), int(m.group(2))
    SCALE = int(args.scale) if args.scale == int(args.scale) else args.scale


def context_args():
    """What every browser context of the picture tools is opened with."""
    return {"viewport": {"width": WIDTH, "height": HEIGHT}, "device_scale_factor": SCALE, "timezone_id": "UTC"}


def say(line):
    log_lines.append(line)
    print(line, flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start(name, args, log_path=None, extra_env=None):
    """Starts a child with the repo's Python; its output goes to `log_path`, or is read by the caller."""
    env = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", PYTHONUNBUFFERED="1", TZ="UTC")   # TZ=UTC: the page servers and the browser (UTC) show one clock
    env.update(extra_env or {})   # a caller's name wins, PYTHONPATH included
    sink = open(log_path, "w", encoding="utf-8") if log_path else subprocess.PIPE
    p = subprocess.Popen([os.path.join(REPO, ".venv/bin/python")] + args, cwd=REPO, env=env,
                         stdout=sink, stderr=subprocess.STDOUT, text=True, bufsize=1)
    if log_path:
        sink.close()
    children.append((name, p))
    say("Started the %s (process %d)." % (name, p.pid))
    return p


class PlayLog:
    """Reads the play's lines as they come, so its pipe never fills."""

    def __init__(self, proc):
        self.lines = []
        self.thread = threading.Thread(target=self._read, args=(proc,), daemon=True)
        self.thread.start()

    def _read(self, proc):
        for line in proc.stdout:
            self.lines.append(line.rstrip())


interrupted = []   # set by the SIGTERM and SIGINT handlers; every wait below raises it in ordinary code


def check_interrupt():
    if interrupted:
        raise KeyboardInterrupt()


def nap(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))
        check_interrupt()
    check_interrupt()


def wait_until(test, what, limit=LIMIT, step=0.1):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        got = test()
        if got:
            return got
        nap(step)
    raise Failure("Gave up after %d s waiting for %s." % (limit, what))


def get_json(port, path, timeout=30):
    with urllib.request.urlopen("http://localhost:%d%s" % (port, path), timeout=timeout) as r:
        return json.load(r)


def parse_time(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def session_clock(port):
    """The session's clock now, as the app works it out from /api/copies (docs/app-screens.md); None before records arrive."""
    c = get_json(port, "/api/copies")
    served = parse_time(c["served_at"])
    best = None
    for o in c.get("others") or []:
        if o.get("newest_record_at") and o.get("last_received_at"):
            t = parse_time(o["newest_record_at"]) + (served - parse_time(o["last_received_at"]))
            best = t if best is None or t > best else best
    if (c.get("own_records") or 0) > 0 and (best is None or served > best):
        best = served
    return best


def pick_browser(pw, given):
    """Returns (executable path or None, one line saying which browser and why)."""
    if given:
        if not os.path.isfile(given):
            raise Failure("The browser given with --browser does not exist: %s" % given)
        return given, "Using the browser given with --browser: %s." % given
    own = re.search(r"-(\d+)/", pw.chromium.executable_path)
    mine = os.path.join(CACHE, "chromium_headless_shell-%s" % own.group(1), SHELL_PATH) if own else ""
    if os.path.isfile(mine):
        return None, "Using Playwright's own Chromium headless shell (build %s)." % own.group(1)
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL_PATH)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    if not builds:
        raise Failure("No Chromium headless shell found in %s; install one with Playwright or give one with --browser PATH." % CACHE)
    return builds[-1], ("Using the newest Chromium headless shell in Playwright's cache, build %s, because Playwright's own "
                        "(build %s) is not there." % (re.search(r"shell-(\d+)/", builds[-1]).group(1), own.group(1) if own else "?"))


def stop_children():
    for name, p in reversed(children):
        if p.poll() is None:
            p.terminate()
    for name, p in reversed(children):
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)
    gone = all(p.poll() is not None for _, p in children)
    say("Stopped %s: %s." % (", ".join("%s (process %d)" % (n, p.pid) for n, p in children) or "nothing",
                             "all have exited" if gone else "SOME ARE STILL RUNNING"))
    return gone


DRAWN_ENV = {}   # {"RELATE_SWITCHES_ON": "product_drawn"} with `--drawn`: the pages the main run takes show the drawn Product


def with_drawn(extra_env):
    """`extra_env` with `product_drawn` added to its RELATE_SWITCHES_ON when `--drawn` is given (never replacing what a play sets)."""
    env = dict(extra_env or {})
    if DRAWN_ENV:
        on = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n]
        env["RELATE_SWITCHES_ON"] = ",".join(on + [n for n in DRAWN_ENV["RELATE_SWITCHES_ON"].split(",") if n not in on])
    return env


def play_and_serve(label, pace, port, extra_env=None, clock=DEMO_CLOCK, via_symlink=False):
    """Plays the example at `pace` into a new folder and serves the played copy on `clock` (a datetime expression; default the example's clock); returns (play, page server, folder).
    `via_symlink` serves the copy through a link in another folder, as the film's Graph shot does."""
    folder = tempfile.mkdtemp(prefix="screen-stills-", dir=os.environ.get("TMPDIR") or "/tmp")
    folders.append(folder)
    play = start("%s play (pace \"%s\")" % (label, pace),
                 ["-m", "gatekeeper.session", "play", SESSION, "--into", folder, "--pace", pace])
    PlayLog(play)
    wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or play.poll() is not None,
               "the played copy's graph folder", 40)
    if play.poll() not in (None, 0):   # an instant play ends by itself, cleanly, once every record is in
        raise Failure("The %s play stopped early." % label)
    copy = os.path.join(folder, "jonathan")
    if via_symlink:
        linked = tempfile.mkdtemp(prefix="screen-stills-link-", dir=os.environ.get("TMPDIR") or "/tmp")
        folders.append(linked)
        copy = os.path.join(linked, "current")
        os.symlink(os.path.join(folder, "jonathan"), copy, target_is_directory=True)
    serve = ["-c", SERVE_AT_CLOCK % clock]   # by default the example's clock, so Demo and Product say the same hours left
    server = start("%s page server on port %d" % (label, port),
                   serve + [copy, "--port", str(port), "--person", "jonathan"],
                   log_path=os.path.join(folder, "pageserver.log"), extra_env=with_drawn(extra_env))

    def answers():
        if server.poll() is not None:
            raise Failure("The page server stopped early.")
        try:
            get_json(port, "/api/changes")
            return True
        except Exception:
            return False
    wait_until(answers, "the page server to answer /api/changes", 40, 0.2)
    return play, server, folder


# True when the screen in the page has finished drawing: the route's own marks are there, nothing says
# "No change with this id", and no loading or empty state shows.
READY = """(want) => {
  const main = document.querySelector('.main');
  if (!main || !document.fonts || document.fonts.status !== 'loaded') return false;
  const nb = main.querySelector('.nb');
  const text = main.innerText || '';
  if (want.notes) return text.trim().length > 40;
  if (nb || /No change with this id/.test(text)) return false;
  if (!want.sel.every(s => !!main.querySelector(s))) return false;
  return true;
}"""


def settled(page, want, what):
    """Waits until the screen is ready and its HTML has not changed for about 0.6 s."""
    state = {"last": None, "since": 0.0}

    def test():
        if not page.evaluate(READY, want):
            state["last"] = None
            return False
        html = page.evaluate("() => document.querySelector('.main').innerHTML")
        now = time.monotonic()
        if html != state["last"]:
            state["last"], state["since"] = html, now
            return False
        return now - state["since"] >= 0.6
    wait_until(test, "the %s screen to finish drawing" % what, 40)


def talk_dock(page, open_):
    """Opens or hides Talk's dock if it is not already so (the choice is kept in the browser, so it is put back after a picture)."""
    page.evaluate("(on) => { var b = document.body.classList.contains('td-open');"
                  " if (b && !on) { var h = document.querySelector('.td-hide'); if (h) h.click(); }"
                  " else if (!b && on) { var o = document.querySelector('.td-opener'); if (o) o.click(); } }", open_)
    nap(0.5)


def take(page, out, name, hash_, want, port, errors, play=None, talk=True):
    """One picture of a route; `talk=False` hides Talk's dock for it (the Notes pictures are taken with the chat closed)."""
    if not talk:
        talk_dock(page, False)
    page.evaluate("(h) => { location.hash = h; }", hash_)
    settled(page, want, name)
    clock = session_clock(port)
    path = os.path.join(out, name + ".png")
    page.screenshot(path=path)
    if not talk:
        talk_dock(page, True)
    say("Took %s (%s) at session time %s UTC." % (path, hash_, clock.strftime("%H:%M:%S") if clock else "unknown"))
    return clock


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors = []
    names = ["product", "product-part", "change", "helpers", "graph", "notes", "new", "product-before", "demo", "event", "product-event", "newchange-breaks",
             "research", "research-card", "change-based-on", "event-write-up", "research-open", "new-research", "notes-research", "notes-added", "event-research"]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = pick_browser(pw, args.browser)
        say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (WIDTH, HEIGHT, SCALE))
        try:
            def new_page(port):
                context = browser.new_context(**context_args())
                page = context.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                page.goto("http://localhost:%d/#/product" % port)
                return context, page

            # ---- version 2 signed, matthew-codex-1 not heard ----
            port = args.port or free_port()
            play, server, folder = play_and_serve("first", PACE_AFTER, port)
            changes = get_json(port, "/api/changes")["changes"]
            wait_until(lambda: len(get_json(port, "/api/changes")["changes"]) == 2, "version 2 in /api/changes", 120, 0.3)
            changes = get_json(port, "/api/changes")["changes"]
            v2 = [c for c in changes if c["current"]][0]
            graph = get_json(port, "/api/graph?version=" + v2["id"])
            parts = graph.get("parts") or {}
            part = [i["id"] for i in graph["items"] if i["id"] in parts and i["name"] == "Background saver"]
            if not part:
                raise Failure("Background saver is not among the version's parts in /api/graph.")
            part_id = part[0]
            hl = [h for h in get_json(port, "/api/helpers")["helpers"] if h["name"] == args.helper]
            if not hl:
                raise Failure("%s is not among /api/helpers." % args.helper)
            helper_id = hl[0]["id"]
            say("Version 2 is %s; Background saver is %s; the helper is %s." % (v2["id"], part_id, helper_id))
            context, page = new_page(port)
            enc = lambda s: urllib.request.quote(s, safe="")
            def at_moment():
                c = session_clock(port)
                return c is not None and c - c.replace(hour=0, minute=0, second=0, microsecond=0) >= MOMENT - datetime.timedelta(seconds=2)
            wait_until(at_moment, "the session clock to reach 11:02:46", 150, 0.2)
            say("The session clock has reached the moment; taking the pictures.")
            moment = []
            moment.append(take(page, out, "product", "#/product", {"sel": [".pr-lists", ".pr-late"]}, port, errors))
            moment.append(take(page, out, "product-part", "#/product/" + enc(part_id), {"sel": [".pr-lists"]}, port, errors))
            moment.append(take(page, out, "change", "#/change/" + enc(v2["id"]), {"sel": [".ch-task"]}, port, errors))
            moment.append(take(page, out, "helpers", "#/helpers/" + enc(helper_id), {"sel": [".hp-name"]}, port, errors))
            moment.append(take(page, out, "graph", "#/graph", {"sel": [".gwrap .gcard", "[data-helper]"]}, port, errors))
            moment.append(take(page, out, "notes", "#/notes", {"notes": True, "sel": []}, port, errors, talk=False))
            moment.append(take(page, out, "new", "#/new", {"sel": ['[data-nw="drop"]']}, port, errors))   # step 1; nothing is typed or sent
            context.close()
            stop_children_of(server, "first page server")
            stop_children_of(play, "first play")
            clocks = [m for m in moment if m]
            if clocks:
                say("Pictures taken between session time %s and %s UTC (aimed at %s, 48 s after the signing at 11:02:00)."
                    % (clocks[0].strftime("%H:%M:%S"), clocks[-1].strftime("%H:%M:%S"), str(MOMENT)))

            # ---- version 1 only ----
            port2 = free_port()
            play2, server2, folder2 = play_and_serve("second", PACE_BEFORE, port2)
            wait_until(lambda: len(get_json(port2, "/api/changes")["changes"]) == 1, "version 1 alone in /api/changes", 60, 0.3)
            context, page = new_page(port2)
            take(page, out, "product-before", "#/product", {"sel": [".pr-lists"]}, port2, errors)
            context.close()
            stop_children_of(server2, "second page server")
            stop_children_of(play2, "second play")

            # ---- every record: the demo story ----
            port3 = free_port()
            play3, server3, folder3 = play_and_serve("third", PACE_ALL, port3)

            story = []

            def story_in():   # the whole story: the instant play has ended and /api/demo has said the same steps twice running
                if play3.poll() is None:
                    return False
                steps = (get_json(port3, "/api/demo").get("demo") or {}).get("steps") or []
                story.append(json.dumps(steps, sort_keys=True))
                return bool(steps) and len(story) > 1 and story[-1] == story[-2]
            wait_until(story_in, "the whole demo story in /api/demo", 60, 0.5)
            # the review of a draft is asked of a running gatekeeper (`up`) on the copy; it signs nothing here
            shared = tempfile.mkdtemp(prefix="screen-stills-shared-", dir=os.environ.get("TMPDIR") or "/tmp")
            folders.append(shared)
            up = start("gatekeeper (up) on the third copy",
                       ["-m", "gatekeeper", "up", os.path.join(folder3, "jonathan"), "--shared", shared, "--helper", "jonathan-helper"],
                       log_path=os.path.join(folder3, "up.log"))
            wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(folder3, "jonathan", "gatekeeper.sock")),
                       "the gatekeeper's socket", 30, 0.2)
            if up.poll() is not None:
                raise Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder3, "up.log")).read()[-300:])
            context, page = new_page(port3)
            take(page, out, "demo", "#/demo", {"sel": [".dm-step"]}, port3, errors)
            take(page, out, "event", "#/event", {"sel": [".ev-row[data-line]", ".ev-row[data-item]"]}, port3, errors)
            take(page, out, "product-event", "#/product", {"sel": [".pr-lists", ".pr-ev"]}, port3, errors)
            # a cut drafted, never signed: Pins dropped, the review step open (nothing is sent but the draft)
            page.evaluate("(h) => { location.hash = h; }", "#/new")
            settled(page, {"sel": ['[data-nw="drop"]']}, "new (for the cut)")
            page.click('[data-nw="drop"][data-id="choice-jonathan-pins"]')
            # stand-in words (picks page)
            page.fill('[data-f="sentence"]', "You paste earlier copies from the keyboard, and nothing stays pinned at the top.")
            page.fill('[data-f="reason"]', "People copy new things all day, so pinned copies go stale.")
            page.click('[data-nw="review"]')
            wait_until(lambda: page.query_selector(".nw-loud") is not None, "the review step's 'This cut breaks'", 40, 0.2)
            page.evaluate("() => document.querySelector('.nw-loud').scrollIntoView({block: 'center'})")
            settled(page, {"sel": [".nw-loud"]}, "New change review")
            path = os.path.join(out, "newchange-breaks.png")
            page.screenshot(path=path)
            say("Took %s (#/new, step 2 with a drafted cut of Pins; not signed)." % path)
            context.close()
            stop_children_of(up, "gatekeeper (up)")

            # ---- the research stills: the same played copy, a page server at the research clock (research is on in switches.json) ----
            port4 = free_port()
            iso_home = tempfile.mkdtemp(prefix="screen-stills-home-", dir=os.environ.get("TMPDIR") or "/tmp")
            folders.append(iso_home)
            server3.terminate()   # the third page server, by its process id (it holds the copy's folder open no longer than needed)
            server3.wait(timeout=20)
            server4 = start("research page server on port %d" % port4,
                            ["-c", SERVE_AT_CLOCK % RESEARCH_CLOCK,
                             os.path.join(folder3, "jonathan"), "--port", str(port4), "--person", "jonathan"],
                            log_path=os.path.join(folder3, "pageserver-research.log"),
                            extra_env={"HOME": iso_home, "RELATE_NO_BROWSER": "1",
                                       # a made-up key and an address nothing listens on: Notes shows the assistant as connected (no "needs Claude Code" notice); nothing is asked of it here
                                       "ANTHROPIC_API_KEY": FAKE_KEY, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:9/v1/messages"})
            def answers4():
                if server4.poll() is not None:
                    raise Failure("The research page server stopped early.")
                try:
                    get_json(port4, "/api/changes")
                    return True
                except Exception:
                    return False
            wait_until(answers4, "the research page server to answer /api/changes", 40, 0.2)
            if get_json(port4, "/api/switches").get("research") is not True:
                raise Failure("The research switch is not on in /api/switches.")
            v2b = [c for c in get_json(port4, "/api/changes")["changes"] if c["current"]][0]
            context, page = new_page(port4)
            take(page, out, "research", "#/research", {"sel": ["#rs-sc", ".rs-sc .rs-ct", "#rs-crew", ".jc-card"]}, port4, errors)
            page.evaluate("(h) => { location.hash = h; }", "#/research")
            settled(page, {"sel": [".jc-card[data-line]"]}, "research (for the card)")
            page.evaluate("() => { const c = [...document.querySelectorAll('.jc-card')].find(x => !x.classList.contains('jc-done')) || document.querySelector('.jc-card');"
                          " c.scrollIntoView({block: 'center'}); }")
            settled(page, {"sel": [".jc-card[data-line]"]}, "research card")
            page.screenshot(path=os.path.join(out, "research-card.png"))
            say("Took %s (#/research, one waiting judgment card in view; nothing typed or sent)." % os.path.join(out, "research-card.png"))
            take(page, out, "change-based-on", "#/change/" + enc(v2b["id"]), {"sel": [".ch-task", ".ch-based"]}, port4, errors)
            page.evaluate("() => document.querySelector('.ch-based').scrollIntoView({block: 'center'})")
            nap(0.4)
            page.screenshot(path=os.path.join(out, "change-based-on.png"))
            take(page, out, "event-write-up", "#/event", {"sel": [".ev-row[data-line]", "#ev-write"]}, port4, errors)
            page.evaluate("() => document.getElementById('ev-write').scrollIntoView({block: 'start'})")
            nap(0.4)
            page.screenshot(path=os.path.join(out, "event-write-up.png"))
            # the redesigned screens (research switch on): Research with its first evidence and a "How we know" opened, then New change, Notes and Event
            take(page, out, "research-open", "#/research", {"sel": ["#rs-sc", ".rs-sc .rs-ct", "#rs-crew", ".jc-card"]}, port4, errors)
            page.locator(".jc-card .fold > summary").first.click()   # a real mouse click, as the film shows it
            settled(page, {"sel": [".jc-card .fold[open]"]}, "research (first evidence open)")
            # the "How we know" of an answered line holds "Change my answer"; the line is found again after the redraw
            page.evaluate("() => { const l = [...document.querySelectorAll('.rs-sl')].find(x => x.querySelector('[data-jc=reopen]')) || document.querySelectorAll('.rs-sl')[1];"
                          " const e = l && l.querySelector('.fold > summary'); if (e) e.setAttribute('data-stills-open', ''); }")
            page.locator(".rs-sl .fold > summary[data-stills-open]").click()   # a real mouse click on the summary found above
            settled(page, {"sel": [".rs-sl .fold[open] [data-jc=reopen]"]}, "research (an answered line's How we know open)")
            page.evaluate("() => { const m = document.querySelector('.rs-main'); if (m) m.scrollTop = 0; }")
            nap(0.4)
            page.screenshot(path=os.path.join(out, "research-open.png"))
            take(page, out, "new-research", "#/new", {"sel": [".nw-side", ".nw-r .srow"]}, port4, errors)
            # the first visit to Notes on this copy, no seen mark: the example's own newest Notes edit (11:03) shows as added lines, in the example's times
            take(page, out, "notes-research", "#/notes", {"sel": [".nt-col", ".asst", ".nt-doc .ln.add", ".nt-bar"]}, port4, errors, talk=False)
            shutil.copyfile(os.path.join(out, "notes-research.png"), os.path.join(out, "notes-added.png"))
            say("Took %s (the same visit: the example's own Notes edit as added lines, Talk hidden)." % os.path.join(out, "notes-added.png"))
            take(page, out, "event-research", "#/event", {"sel": [".ev-row[data-line]", ".ev-side"]}, port4, errors)
            context.close()
        finally:
            browser.close()
    return errors, [os.path.join(out, n + ".png") for n in names]


FAKE_KEY = "sk-ant-stand-in-not-a-real-key"   # made up; the stand-in never checks it
PASTE = os.path.join("tests", "fixtures", "assistant", "pasted.txt")   # a team chat that changes the product: the stand-in drafts a change from it
# stand-in words (picks page): the team chat pasted in Talk for the Notes picture; it asks nothing of the signed product
TEAM_CHAT = """Jonathan: Who is Clipboard really for, though?
Emma: People who copy several things on an iPhone and paste them later, in another app.
Matthew: And people who type fast and will not stop to open an app.
Jonathan: Do we save images, or only text?
Emma: I would not decide that yet. Images are big.
Matthew: The helpers kept copies for 8 hours without a pin. Is that long enough?
Jonathan: I do not know. Some people want a whole day.
Emma: Let's leave how long a copy is kept open for now.
Jonathan: Agreed. Who it is for is clear enough to write down."""


def notes_newest(port):
    """The newest Notes edit's id, or "" (also while the page server is busy with the write: a slow answer is not an error)."""
    try:
        return get_json(port, "/api/notes").get("newest") or ""
    except OSError:
        return ""


def run_assistant(args):
    """The Talk assistant pictures, against a stand-in for Anthropic (standin_anthropic.py): Talk with a team
    chat pasted and answered (`talk-paste-standin`), and New change with the change Talk drafted from a chat that changes the product, one row accepted."""
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors = []
    paste = open(os.path.join(REPO, PASTE), encoding="utf-8").read().strip()
    from playwright.sync_api import sync_playwright
    standin_port = free_port()
    start("stand-in for Anthropic on port %d" % standin_port,
          [os.path.join("tools", "screen-stills", "standin_anthropic.py"), str(standin_port)])

    def listening():
        s = socket.socket()
        try:
            return s.connect_ex(("127.0.0.1", standin_port)) == 0
        finally:
            s.close()
    wait_until(listening, "the stand-in to listen", 20, 0.2)
    with sync_playwright() as pw:
        exe, why = pick_browser(pw, args.browser)
        say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (WIDTH, HEIGHT, SCALE))
        try:
            port = args.port or free_port()
            iso_home = tempfile.mkdtemp(prefix="screen-stills-home-", dir=os.environ.get("TMPDIR") or "/tmp")
            folders.append(iso_home)
            env = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1",
                   "RELATE_ANTHROPIC_URL": "http://127.0.0.1:%d/v1/messages" % standin_port, "ANTHROPIC_API_KEY": FAKE_KEY}
            play, server, folder = play_and_serve("assistant", PACE_ALL, port, env, RESEARCH_CLOCK)
            copy = os.path.join(folder, "jonathan")
            wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
            wait_until(lambda: len(get_json(port, "/api/changes")["changes"]) == 2, "version 2 in /api/changes", 120, 0.3)
            # Talk and Notes record through a running gatekeeper under a helper's slip (the same setup as tools/talk-check/check.py)
            made = subprocess.run([os.path.join(REPO, ".venv/bin/python"), os.path.join(REPO, "tools/talk-check/make_helper.py"), copy, "stills-helper"],
                                  cwd=REPO, env=dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC"), capture_output=True, text=True)
            if made.returncode:
                raise Failure("make_helper.py failed: " + made.stderr[-300:])
            shared = tempfile.mkdtemp(prefix="screen-stills-shared-", dir=os.environ.get("TMPDIR") or "/tmp")
            folders.append(shared)
            up = start("gatekeeper (up) on the assistant copy",
                       ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "stills-helper", "--every", "1"],
                       log_path=os.path.join(folder, "up.log"))
            wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
            if up.poll() is not None:
                raise Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
            info = get_json(port, "/api/notes")
            if info.get("source") != "key":
                raise Failure("The page server does not report the key source for Notes: %s" % info)
            say("The page server's Notes source is %s (a made-up key, the stand-in's address)." % info["source"])
            context = browser.new_context(**context_args())
            context.clock.set_fixed_time(datetime.datetime(2026, 12, 11, 18, 0, tzinfo=datetime.timezone.utc))   # the sky follows the page's clock, as the server's
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/product" % port)
            settled(page, {"sel": [".pr-lists"]}, "product")
            wait_until(lambda: page.query_selector(".td-head .td-tab") is not None, "the chat's tabs", 40, 0.2)
            page.click('.td-tab[data-tab="team"]')
            talk_dock(page, True)

            def ask(words, done, what):
                """Puts `words` in Talk's box with App.talkDock.open, sends them and waits for `done` in the chat."""
                page.evaluate("(t) => App.talkDock.open(t)", words)
                wait_until(lambda: page.query_selector("#td-in") is not None and page.input_value("#td-in") == words, "the pasted chat in the box", 20, 0.2)
                page.click('[data-td="ask"]')
                wait_until(lambda: done in page.evaluate("() => (document.querySelector('.td-body') || {innerText: ''}).innerText"), what, 60, 0.2)
                nap(1.0)

            ask(TEAM_CHAT, "Nothing in the signed product changes", "Talk's answer to the pasted chat")
            page.evaluate("() => { var b = document.querySelector('.td-body'); if (b) b.scrollTop = b.scrollHeight; }")
            nap(0.6)
            path = os.path.join(out, "talk-paste-standin.png")
            page.screenshot(path=path)
            say("Took %s (#/product, Talk open on Team: the pasted team chat sent, Talk's answer showing)." % path)
            wait_until(lambda: notes_newest(port), "the assistant's first Notes edit", 90, 0.3)
            # a chat that changes the product: Talk drafts the change and opens it in New change
            # the stills copy has no passkey made for this address, so New change would open on its "Make a passkey" box; the picture shows the screen
            # as it is for a person already admitted (nothing is signed)
            page.route("**/api/passkey", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"person": "jonathan", "state": "admitted"})))
            page.evaluate("(h) => { location.hash = h; }", "#/product")
            settled(page, {"sel": [".pr-lists"]}, "product (for the draft)")
            talk_dock(page, True)   # the chat is open already after the first ask; this opens it only if a screen change folded it away
            wait_until(lambda: page.query_selector("#td-in") is not None, "the chat to open again", 20, 0.2)
            before = len(page.query_selector_all(".td a.tc-open"))
            ask(paste, "A change is drafted from what you said", "Talk's drafted change")
            try:
                wait_until(lambda: len(page.query_selector_all(".td a.tc-open")) > before, "the drafted change's 'Open in New change' link", 40, 0.2)
            except Failure:
                page.screenshot(path=os.path.join(out, "debug-no-link.png"))
                try:
                    turns = get_json(port, "/api/talk", timeout=30).get("turns") or []
                    last = turns[-1] if turns else {}
                    seen = "newest turn: status %r, drafted %r, draft %r, draft_problem %r, reason %r" % (
                        last.get("status"), last.get("drafted"), last.get("draft"), last.get("draft_problem"), last.get("reason"))
                except (OSError, ValueError) as e:
                    seen = "the turns could not be read (%s)" % e
                raise Failure("No 'Open in New change' link after the chat; %s; Talk shows: %s" % (seen, page.evaluate(
                    "() => ((document.querySelector('.td-body') || {innerText: ''}).innerText).slice(-300) + ' ## ' + [...document.querySelectorAll('.td .tc-b, .td .tc-note, .td a')].map(e => e.className + ':' + e.textContent.trim().slice(0, 60)).join(' | ')")))
            page.locator(".td a.tc-open").last.click()
            wait_until(lambda: "#/new/suggested/" in page.evaluate("location.hash"), "the suggested form to open", 30, 0.2)
            wait_until(lambda: page.query_selector('[data-nw="sg-all"]') is not None, "the ready suggestion to show", 40, 0.2)
            page.click('[data-nw="sg-stays"]')
            settled(page, {"sel": ['[data-nw="sg-all"]', '[data-nw="review"]']}, "suggested New change")
            path2 = os.path.join(out, "new-suggested-standin.png")
            page.screenshot(path=path2)
            say("Took %s (%s, one row accepted)." % (path2, page.evaluate("location.hash")))
            context.close()
            stop_children_of(up, "gatekeeper (up)")
            stop_children_of(server, "page server")
        finally:
            browser.close()
    return errors, [os.path.join(out, n + ".png") for n in ("talk-paste-standin", "new-suggested-standin")]


def run_switch(args):
    """The pictures of a screen that is switched off in `switches.json`, with only its own switch added through
    RELATE_SWITCHES_ON (`--switch decided`), on the saved example played to its end at the example's clock:
    `decided.png` is Product scrolled to its "AI decided" feed."""
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors = []
    from playwright.sync_api import sync_playwright
    port = args.port or free_port()
    iso_home = tempfile.mkdtemp(prefix="screen-stills-home-", dir=os.environ.get("TMPDIR") or "/tmp")
    folders.append(iso_home)
    play, server, folder = play_and_serve("%s switch" % args.switch, PACE_ALL, port, clock=RESEARCH_CLOCK,
                                          extra_env={"RELATE_SWITCHES_ON": args.switch, "HOME": iso_home, "RELATE_NO_BROWSER": "1"})
    if get_json(port, "/api/switches").get(args.switch) is not True:
        raise Failure("The %s switch is not on in /api/switches." % args.switch)
    with sync_playwright() as pw:
        exe, why = pick_browser(pw, args.browser)
        say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        try:
            context = browser.new_context(**context_args())
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/product" % port)
            settled(page, {"sel": [".pr-lists"]}, "product")
            wait_until(lambda: page.query_selector(".pr-dec") is not None, "the AI decided feed", 40, 0.2)
            page.evaluate("() => document.querySelector('.pr-dec').scrollIntoView({block: 'center'})")
            name = "decided"
            nap(0.6)
            path = os.path.join(out, name + ".png")
            page.screenshot(path=path)
            say("Took %s (#/product, %s switch on)." % (path, args.switch))
            context.close()
        finally:
            browser.close()
    return errors, [os.path.join(out, name + ".png")]


def stop_children_of(proc, label):
    """Stops one child early by its process id (the first play, once its pictures are taken)."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def main():
    ap = argparse.ArgumentParser(description="Take a still picture of each app screen on the saved example.")
    ap.add_argument("out_dir")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--helper", default=LATE_HELPER,
                    help="the helper selected on the Agents picture (default %s)" % LATE_HELPER)
    ap.add_argument("--assistant", action="store_true",
                    help="take only the two Talk assistant pictures (talk-paste-standin, new-suggested-standin), against a stand-in for Anthropic")
    ap.add_argument("--switch", choices=("decided",),
                    help="take only that screen's picture (decided.png), with only its own switch on")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    ap.add_argument("--drawn", action="store_true",
                    help="serve every picture's page with the product_drawn switch on (RELATE_SWITCHES_ON), so Product shows the drawing")
    add_size_args(ap)
    args = ap.parse_args()
    if args.drawn:
        DRAWN_ENV["RELATE_SWITCHES_ON"] = "product_drawn"
    apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: interrupted.append("INT"))
    code = 0
    files = []
    try:
        errors, files = (run_assistant if args.assistant else run_switch if args.switch else run)(args)
        console = [e for e in errors if e.startswith(("console", "page error"))]
        say("Page console errors: %s." % ("none" if not console else "; ".join(console)))
        missing = [f for f in files if not os.path.isfile(f)]
        for f in missing:
            say("PROBLEM: no picture %s" % f)
        for e in errors:
            say("PROBLEM: " + e)
        code = 1 if errors or missing else 0
        if not code:
            say("Pictures: " + ", ".join(files))
    except Failure as e:
        say("Failed: %s" % e)
        code = 1
    except KeyboardInterrupt:
        say("Interrupted.")
        code = 1
    except Exception as e:
        say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not stop_children():
            code = 1
        for d in folders:
            shutil.rmtree(d, ignore_errors=True)
        say("Removed the temporary folders.")
        try:
            with open(os.path.join(os.path.abspath(args.out_dir), "stills.log"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(log_lines) + "\n")
        except OSError:
            pass
    sys.exit(code)


if __name__ == "__main__":
    main()
