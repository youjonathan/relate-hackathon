"""Takes the stills of Product with the `product_lead` switch on and off, with Talk's chat open and hidden.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-lead/stills.py OUT_DIR [--at 11:04,11:09] [--port N] [--browser PATH] [--strict]

For each time in --at (UTC clock times on the saved example's day) it plays demo/sessions/example into a new
folder under $TMPDIR up to that time, serves the played copy with the page server (--person jonathan) and takes four
1440 x 900 pictures of #/product in headless Chromium (time zone UTC): `product_lead` on and off, each with Talk's
docked chat open and hidden. Names: on-open-1104.png, on-hidden-1104.png, off-open-1104.png, off-hidden-1104.png.
`talk` is on in all four; both switches are set only through RELATE_SWITCHES_ON, never in switches.json. Every
program it starts has TZ=UTC. It writes stills.json beside the pictures and stops everything it started by
process id (tools/product-lead/README.md).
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

SESSION = "demo/sessions/example"
CLOCK = "datetime(2026, 12, 11, 18, 0, tzinfo=timezone.utc)"   # the page server's clock: 8 hours before the example event's deadline (2026-12-12T02:00Z), as in tools/screen-stills
LIMIT = 90         # seconds any single wait may take
GRACE = 10         # seconds the screen gets to draw the demo before the still is taken anyway (a build without the layout never draws it)
WIDTH, HEIGHT = 1440, 900
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL_PATH = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
REPO = os.getcwd()
DOCK_KEY = "td-open"   # Talk's localStorage key ('0' = the person hid the panel; src/gatekeeper/app/talk-dock.js)
CASES = (("on", "open"), ("on", "hidden"), ("off", "open"), ("off", "hidden"))

children = []      # (name, Popen), stopped in the end
folders = []       # the tool's own temporary folders, deleted in the end


class Failure(Exception):
    pass


def say(line):
    print(line, flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start(name, args, log_path=None, extra_env=None):
    """Starts a child with the repo's Python; its output goes to `log_path`, or is read by the caller."""
    env = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", PYTHONUNBUFFERED="1", TZ="UTC", **(extra_env or {}))   # TZ=UTC: the page servers and the browser (UTC) show one clock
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
        self.thread = threading.Thread(target=lambda: [None for _ in proc.stdout], daemon=True)
        self.thread.start()


interrupted = []   # set by the SIGTERM and SIGINT handlers; every wait raises it in ordinary code


def nap(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))
        if interrupted:
            raise KeyboardInterrupt()
    if interrupted:
        raise KeyboardInterrupt()


def wait_until(test, what, limit=LIMIT, step=0.1):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        got = test()
        if got:
            return got
        nap(step)
    raise Failure("Gave up after %d s waiting for %s." % (limit, what))


def get_json(port, path):
    with urllib.request.urlopen("http://localhost:%d%s" % (port, path), timeout=5) as r:
        return json.load(r)


def parse_time(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def newest_record(port):
    """The time of the newest record the played copy holds (UTC), or None."""
    c = get_json(port, "/api/copies")
    times = [parse_time(o["newest_record_at"]) for o in (c.get("others") or []) if o.get("newest_record_at")]
    return max(times) if times else None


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
    return builds[-1], "Using the newest Chromium headless shell in Playwright's cache, build %s." % re.search(r"shell-(\d+)/", builds[-1]).group(1)


def stop_one(proc):
    """Stops one child by its process id."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def stop_children():
    for name, p in reversed(children):
        stop_one(p)
    gone = all(p.poll() is not None for _, p in children)
    say("Stopped %s: %s." % (", ".join("%s (process %d)" % (n, p.pid) for n, p in children) or "nothing",
                             "all have exited" if gone else "SOME ARE STILL RUNNING"))
    return gone


def commit():
    def git(*a):
        return subprocess.run(["git"] + list(a), cwd=REPO, capture_output=True, text=True).stdout.strip()
    sha = git("rev-parse", "--short", "HEAD")
    return sha + (" (with uncommitted changes)" if git("status", "--porcelain", "--untracked-files=no") else "")


def pace_for(at):
    return "instant until %s:00, 0.0001x" % at


def serve(label, port, switches, folder, log_name):
    iso_home = tempfile.mkdtemp(prefix="product-lead-home-", dir=os.environ.get("TMPDIR") or "/tmp")
    folders.append(iso_home)
    server = start("%s page server on port %d" % (label, port),
                   ["-c", "import sys; from datetime import datetime, timezone; from gatekeeper import demostate, pageserver; "
                          "demostate.utcnow = lambda: %s; sys.exit(pageserver.main(sys.argv[1:]))" % CLOCK,
                    os.path.join(folder, "jonathan"), "--port", str(port), "--person", "jonathan"],
                   log_path=os.path.join(folder, log_name),
                   extra_env={"RELATE_SWITCHES_ON": switches, "HOME": iso_home, "RELATE_NO_BROWSER": "1"})

    def answers():
        if server.poll() is not None:
            raise Failure("The %s page server stopped early." % label)
        try:
            get_json(port, "/api/changes")
            return True
        except Exception:
            return False
    wait_until(answers, "the %s page server to answer /api/changes" % label, 40, 0.2)
    return server


def settled(page, port, want_demo, strict, what):
    """Waits until the screen has drawn its data: the event read, the fonts, the dock, what only this build of Product
    draws (with the layout on: its root `.pl-ov` and either its demo rows or its "No demo steps yet" line; with it off:
    the built Product's own `.pr-ov`) and its HTML unchanged for 0.6 s. The sky asks for /api/demo and /api/event
    itself, so the requests prove nothing; what is drawn does. Returns whether Product drew the demo."""
    state = {"last": None, "since": 0.0, "demo_since": None}

    def has(part):
        names = page.evaluate("() => performance.getEntriesByType('resource').map(e => e.name)")
        return any(part in n for n in names)

    def drew_demo():
        return page.evaluate("() => !!document.querySelector('.pl-ov') && !!document.querySelector('.pl-ov .pl-ds, .pl-ov .pl-nod')")

    def test():
        main_ok = page.evaluate("() => { const m = document.querySelector('.main');"
                                " return !!m && (m.innerText || '').trim().length > 40 && !!document.fonts && document.fonts.status === 'loaded'"
                                " && !/Loading|not built yet/.test(m.innerText || '') && !!document.querySelector('.td-head, .td-opener'); }")
        if not (main_ok and has("/api/event")):
            state["last"] = None
            return False
        if want_demo:
            if not drew_demo():
                if state["demo_since"] is None:
                    state["demo_since"] = time.monotonic()
                if time.monotonic() - state["demo_since"] < GRACE:
                    return False
                if strict:
                    raise Failure("The %s screen never drew the demo with product_lead on (--strict)." % what)
        elif not page.evaluate("() => !!document.querySelector('.pr-ov') && !document.querySelector('.pl-ov')"):
            state["last"] = None
            return False
        html = page.evaluate("() => document.body.innerHTML")
        now = time.monotonic()
        if html != state["last"]:
            state["last"], state["since"] = html, now
            return False
        return now - state["since"] >= 0.6
    wait_until(test, "the %s screen to finish drawing" % what, 60)
    return want_demo and drew_demo()


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    ats = [t.strip() for t in args.at.split(",") if t.strip()]
    for t in ats:
        if not re.fullmatch(r"\d\d:\d\d", t):
            raise Failure("--at takes HH:MM times, comma-separated; got %r." % t)
    errors, stills = [], []
    sha = commit()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = pick_browser(pw, args.browser)
        say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        say("Started headless Chromium at %dx%d, time zone UTC." % (WIDTH, HEIGHT))
        try:
            for at in ats:
                folder = tempfile.mkdtemp(prefix="product-lead-", dir=os.environ.get("TMPDIR") or "/tmp")
                folders.append(folder)
                play = start("play to %s" % at, ["-m", "gatekeeper.session", "play", SESSION, "--into", folder, "--pace", pace_for(at)])
                PlayLog(play)
                wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or play.poll() is not None, "the played copy's graph folder", 40)
                if play.poll() not in (None, 0):
                    raise Failure("The play to %s stopped early." % at)
                for sw in ("on", "off"):
                    port = args.port or free_port()
                    switches = "talk,product_lead" if sw == "on" else "talk"
                    server = serve("%s %s" % (sw, at), port, switches, folder, "pageserver-%s.log" % sw)
                    sws = get_json(port, "/api/switches")
                    if sws.get("talk") is not True or sws.get("product_lead", False) is not (sw == "on"):
                        if not (sw == "on" and "product_lead" not in sws):
                            raise Failure("/api/switches does not say talk on and product_lead %s: %s" % (sw, sws))
                    day = None
                    target = None

                    def at_time():
                        nonlocal day, target
                        got = newest_record(port)
                        if got is None:
                            return False
                        day = got
                        target = got.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
                        return got >= target - datetime.timedelta(seconds=90)
                    wait_until(at_time, "the played copy to hold the records up to %s" % at, 150, 0.3)
                    record_at = newest_record(port)
                    for state in ("open", "hidden"):
                        context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, timezone_id="UTC")
                        context.add_init_script("try { localStorage.setItem('%s', '%s'); } catch (e) {}" % (DOCK_KEY, "1" if state == "open" else "0"))
                        page = context.new_page()
                        page_errors = []
                        page.on("console", lambda m, pe=page_errors: pe.append("console: " + m.text) if m.type == "error" else None)
                        page.on("pageerror", lambda e, pe=page_errors: pe.append("page error: " + str(e)))
                        page.goto("http://localhost:%d/#/product" % port)
                        name = "%s-%s-%s" % (sw, state, at.replace(":", ""))
                        demo_read = settled(page, port, sw == "on", args.strict, name)
                        is_open = page.evaluate("() => document.body.classList.contains('td-open')")
                        has_opener = page.evaluate("() => !!document.querySelector('.td-opener')")
                        if (state == "open") != is_open or (state == "hidden") != has_opener:
                            raise Failure("%s: the chat is not %s (td-open %s, opener %s)." % (name, state, is_open, has_opener))
                        path = os.path.join(out, name + ".png")
                        page.screenshot(path=path)
                        say("Took %s (#/product, product_lead %s, chat %s, played to %s, newest record %s UTC)."
                            % (path, sw, state, at, record_at.strftime("%H:%M:%S")))
                        stills.append({"name": name + ".png", "time": at, "newest_record": record_at.strftime("%H:%M:%S"),
                                       "switches": switches.split(","), "product_lead": sw, "chat": state,
                                       "demo_read": demo_read, "commit": sha, "page_errors": list(page_errors)})
                        errors += ["%s: %s" % (name, e) for e in page_errors]
                        context.close()
                    stop_one(server)
                stop_one(play)
        finally:
            browser.close()
    with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
        json.dump({"commit": sha, "clock": "page server clock 2026-12-11T18:00Z (8 hours before the event's deadline); time zone UTC",
                   "stills": stills}, fh, indent=2)
        fh.write("\n")
    return errors, [os.path.join(out, s["name"]) for s in stills], len(ats) * len(CASES)


def main():
    ap = argparse.ArgumentParser(description="Product stills, product_lead on and off, Talk's chat open and hidden.")
    ap.add_argument("out_dir")
    ap.add_argument("--at", default="11:04,11:09", help="UTC clock times on the example's day, comma-separated (default 11:04,11:09)")
    ap.add_argument("--port", type=int, default=0, help="the page servers' port (a free one by default; never 8770)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    ap.add_argument("--strict", action="store_true", help="fail when the screen with product_lead on never draws the demo")
    args = ap.parse_args()
    if args.port == 8770:
        sys.exit("Port 8770 is never used.")
    signal.signal(signal.SIGTERM, lambda *_: interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: interrupted.append("INT"))
    code = 0
    try:
        errors, files, want = run(args)
        missing = [f for f in files if not os.path.isfile(f)]
        for e in errors:
            say("PROBLEM: page error " + e)
        for f in missing:
            say("PROBLEM: no picture %s" % f)
        code = 1 if errors or missing or len(files) != want else 0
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
    sys.exit(code)


if __name__ == "__main__":
    main()
