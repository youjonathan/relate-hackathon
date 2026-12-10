"""Takes the stills of the Product screen with the `product_drawn` switch on: nothing selected, and Pins selected.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-drawn/stills.py OUT_DIR [--at 11:09] [--port N] [--browser PATH]

It plays demo/sessions/example into a new folder under $TMPDIR up to --at (a UTC time on the example's day), serves the played
copy with the page server (--person jonathan, RELATE_SWITCHES_ON=product_drawn), and takes two 1440 x 900 pictures of #/product in
headless Chromium (time zone UTC, Talk's chat hidden): `nothing-selected.png` and `pins-selected.png`. Every program it starts has
TZ=UTC and is stopped by the process id it noted, also on Ctrl-C.

STAND-IN, until the back end is built: the page server does not yet serve the kit files and its drawing read answers 501. The server
program this tool starts is wrapped so that (1) /app/product-kit.js and .css are served and (2) GET /api/product/drawing answers a
fixed answer made here from the Clipboard example tree (src/gatekeeper/app/product-examples/clipboard.json) with the played copy's
real part ids. Nothing in the repo is changed by it; once the real routes answer, delete the two marked blocks.
"""
import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import shutil
import urllib.request

sys.path.insert(0, os.path.join(os.getcwd(), "tools", "product-lead"))
import stills as base   # the product-lead tool: browser finding, page-server start, waits

SESSION = base.SESSION
REPO = base.REPO
WIDTH, HEIGHT = 1440, 900
TREE = os.path.join(REPO, "src/gatekeeper/app/product-examples/clipboard.json")
TREE_PARTS = {"keyboard-row": "Keyboard row", "pins": "Pins", "laptop-link": "Laptop link", "history": "History"}

# STAND-IN (remove once GET /api/product/drawing answers): serve the kit files and answer the read from a file this tool writes
WRAP = ("import os, sys, json; from datetime import datetime, timezone; from gatekeeper import demostate, pageserver, drawingroutes; "
        "demostate.utcnow = lambda: %s; "
        "pageserver.APP_FILES.update({'product-kit.js': 'text/javascript', 'product-kit.css': 'text/css'}); "
        "exec(\"def _get(self, name, argument, data):\\n"
        " p = os.environ['PD_ANSWER']\\n"
        " if not os.path.exists(p): raise NotImplementedError\\n"
        " a = json.load(open(p)); a['version'] = argument\\n"
        " return 200, a\\n\"); "
        "drawingroutes.DrawingRoutes.get = _get; "
        "sys.exit(pageserver.main(sys.argv[1:]))")


def fixed_answer(port):
    """The drawing read's answer for the current version, from the Clipboard tree and the played copy's graph."""
    ver = [c for c in base.get_json(port, "/api/changes")["changes"] if c.get("current")][0]
    graph = base.get_json(port, "/api/graph?version=" + ver["id"])
    ids = {i["name"]: i["id"] for i in graph["items"] if i["kind"] == "Choice" and i.get("name")}
    by_tree = {k: ids[v] for k, v in TREE_PARTS.items() if v in ids}
    tree = json.load(open(TREE, encoding="utf-8"))

    def walk(b):
        if b.get("part") in by_tree:
            b["part"] = by_tree[b["part"]]
        for c in b.get("children", []):
            walk(c)
    walk(tree)
    names = {v: k for k, v in ids.items()}
    parts = [{"id": pid, "title": names.get(pid, pid), "state": "live"}   # a drawing of the asked version: its live parts only
             for pid, st in graph["parts"].items() if st != "dropped"]
    return {"version": ver["id"], "shows": "drawn", "shows_line": "Drawn from the plan", "from_version": None, "frame": "phone",
            "frames": ["phone", "android", "tablet", "browser", "desktop", "terminal", "diagram"], "tree": tree, "picture": None,
            "regions": [], "parts": parts, "sketch": {"state": "done"}, "can_record": True, "can_record_why": ""}, by_tree


def serve(port, folder, answer_file):
    iso_home = tempfile.mkdtemp(prefix="product-drawn-home-", dir=os.environ.get("TMPDIR") or "/tmp")
    base.folders.append(iso_home)
    server = base.start("page server on port %d" % port,
                        ["-c", WRAP % base.CLOCK, os.path.join(folder, "jonathan"), "--port", str(port), "--person", "jonathan"],
                        log_path=os.path.join(folder, "pageserver.log"),
                        extra_env={"RELATE_SWITCHES_ON": "product_drawn", "HOME": iso_home, "RELATE_NO_BROWSER": "1", "PD_ANSWER": answer_file})

    def answers():
        if server.poll() is not None:
            raise base.Failure("The page server stopped early.")
        try:
            base.get_json(port, "/api/changes")
            return True
        except Exception:
            return False
    base.wait_until(answers, "the page server to answer /api/changes", 40, 0.2)
    return server


def settled(page):
    """Waits for the split to be drawn (the kit's phone and the rows), the fonts, and 0.6 s of an unchanged page."""
    state = {"last": None, "since": 0.0}

    def test():
        ok = page.evaluate("() => !!document.querySelector('.pd .pd-pr') && !!document.querySelector('.pd .pk-root') && document.fonts.status === 'loaded'")
        if not ok:
            state["last"] = None
            return False
        html = page.evaluate("() => document.querySelector('.pd').innerHTML + document.querySelector('.pd').className")
        now = time.monotonic()
        if html != state["last"]:
            state["last"], state["since"] = html, now
            return False
        return now - state["since"] >= 0.6
    base.wait_until(test, "the product drawn to finish drawing", 60)


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    at = args.at
    if not re.fullmatch(r"\d\d:\d\d", at):
        raise base.Failure("--at takes an HH:MM time; got %r." % at)
    errors, files = [], []
    from playwright.sync_api import sync_playwright
    folder = tempfile.mkdtemp(prefix="product-drawn-", dir=os.environ.get("TMPDIR") or "/tmp")
    base.folders.append(folder)
    play = base.start("play to %s" % at, ["-m", "gatekeeper.session", "play", SESSION, "--into", folder, "--pace", base.pace_for(at)])
    base.PlayLog(play)
    base.wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or play.poll() is not None, "the played copy's graph folder", 40)
    answer_file = os.path.join(folder, "drawing-answer.json")
    port = args.port or base.free_port()
    server = serve(port, folder, answer_file)

    def at_time():
        got = base.newest_record(port)
        if got is None:
            return False
        target = got.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        return got >= target - base.datetime.timedelta(seconds=90)
    base.wait_until(at_time, "the played copy to hold the records up to %s" % at, 150, 0.3)
    base.stop_one(play)   # the played copy is whole now; the answer is made from its graph
    answer, by_tree = fixed_answer(port)
    with open(answer_file, "w", encoding="utf-8") as fh:
        json.dump(answer, fh)
    base.say("Made the stand-in drawing answer (parts %s)." % ", ".join(sorted(by_tree)))
    with sync_playwright() as pw:
        exe, why = base.pick_browser(pw, args.browser)
        base.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        base.say("Started headless Chromium at %dx%d, time zone UTC." % (WIDTH, HEIGHT))
        try:
            context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, timezone_id="UTC")
            context.add_init_script("try { localStorage.setItem('%s', '0'); } catch (e) {}" % base.DOCK_KEY)
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/product" % port)
            settled(page)
            for name, hash_ in (("nothing-selected", None), ("pins-selected", "#/product/" + by_tree["pins"])):
                if hash_:
                    page.evaluate("h => { location.hash = h; }", hash_)
                    base.wait_until(lambda: page.evaluate("() => !!document.querySelector('.pd .pd-pr.pd-on')"), "the Pins row to light", 20)
                    settled(page)
                path = os.path.join(out, name + ".png")
                page.screenshot(path=path)
                files.append(path)
                base.say("Took %s." % path)
            context.close()
        finally:
            browser.close()
    base.stop_one(server)
    return errors, files


def main():
    ap = argparse.ArgumentParser(description="Product drawn stills: nothing selected, Pins selected.")
    ap.add_argument("out_dir")
    ap.add_argument("--at", default="11:09", help="a UTC clock time on the example's day (default 11:09)")
    ap.add_argument("--port", type=int, default=0, help="the page server's port (a free one by default; never 8770 or 8765)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    if args.port in (8770, 8765):
        sys.exit("Ports 8770 and 8765 are never used.")
    signal.signal(signal.SIGTERM, lambda *_: base.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: base.interrupted.append("INT"))
    code = 0
    try:
        errors, files = run(args)
        for e in errors:
            base.say("PROBLEM: page error " + e)
        code = 1 if errors or len(files) != 2 else 0
    except base.Failure as e:
        base.say("Failed: %s" % e)
        code = 1
    except KeyboardInterrupt:
        base.say("Interrupted.")
        code = 1
    except Exception as e:
        base.say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not base.stop_children():
            code = 1
        for d in base.folders:
            shutil.rmtree(d, ignore_errors=True)
        base.say("Removed the temporary folders.")
    sys.exit(code)


if __name__ == "__main__":
    main()
