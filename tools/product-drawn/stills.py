"""Takes the stills of the Product screen with the `product_drawn` switch on, from the real page server and the played example.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-drawn/stills.py OUT_DIR [--at 11:09] [--only NAMES] [--port N] [--browser PATH]

Each scene plays demo/sessions/example into its own new folder under $TMPDIR, serves the played copy with the page server
(--person jonathan, RELATE_SWITCHES_ON=product_drawn) and takes 1440 x 900 pictures of #/product in headless Chromium (time zone
UTC, Talk's chat hidden). The scenes (`--only` takes some of them, comma-separated; all by default):
  main         nothing-selected.png and pins-selected.png: the example's own drawing of the current version, at --at
  plain        plain-fallback.png: the first version, which has no drawing, so the plain fallback is drawn
  plan-change  plan-change-being-drawn.png and plan-change-not-placed.png: in a throwaway copy of the played example a new
               version is recorded (it keeps four parts, drops Laptop link and adds Search) and shown before any drawing exists,
               first with its run marked running, then refused; no model is called (the run's state file is written here, so
               the page server starts none)
  frames       frame-browser.png and frame-diagram.png: the frame switched through POST /api/product/drawing/frame, which
               needs a gatekeeper running on the throwaway copy (started here with `gatekeeper up`; the copy is renamed
               `jonathan` in its throwaway home, since the example's helper slip names that copy)
It calls no model (no key; the model's address is a closed port). Every program it starts has TZ=UTC and is stopped by the process id it noted, also on Ctrl-C.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.getcwd(), "tools", "product-lead"))
import stills as base   # the product-lead tool: browser finding, page-server start, waits

SESSION = base.SESSION
REPO = base.REPO
WIDTH, HEIGHT = 1440, 900
SCENES = ("main", "plain", "plan-change", "frames")
NEW_VERSION = "version-plan-change"
NEW_VERSION_AT = "2026-11-28T11:31:00Z"


def play_to(at):
    """Plays the example into a new folder up to `at` (HH:MM, UTC) and serves it; returns (play, folder, server, port)."""
    folder = tempfile.mkdtemp(prefix="product-drawn-", dir=os.environ.get("TMPDIR") or "/tmp")
    base.folders.append(folder)
    play = base.start("play to %s" % at, ["-m", "gatekeeper.session", "play", SESSION, "--into", folder, "--pace", base.pace_for(at)])
    base.PlayLog(play)
    base.wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or play.poll() is not None, "the played copy's graph folder", 40)
    return play, folder


def serve(folder, port):
    return base.serve("product drawn", port, "product_drawn", folder, "pageserver-%d.log" % port)


def wait_for_time(port, at):
    def at_time():
        got = base.newest_record(port)
        if got is None:
            return False
        target = got.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        return got >= target - base.datetime.timedelta(seconds=90)
    base.wait_until(at_time, "the played copy to hold the records up to %s" % at, 150, 0.3)


def post_json(port, path, body):
    req = urllib.request.Request("http://localhost:%d%s" % (port, path), data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Origin": "http://localhost:%d" % port})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def settled(page, frame=None):
    """Waits for the split to be drawn (the kit's frame and the rows), the fonts, and 0.6 s of an unchanged page."""
    state = {"last": None, "since": 0.0}
    want = "document.querySelector('.pd .pk-root%s')" % ("[data-frame=\"%s\"]" % frame if frame else "")

    def test():
        ok = page.evaluate("() => !!document.querySelector('.pd .pd-pr') && !!%s && document.fonts.status === 'loaded'" % want)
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


def shoot(page, out, name, files):
    path = os.path.join(out, name + ".png")
    page.screenshot(path=path)
    files.append(path)
    base.say("Took %s." % path)


def scene_main(ctx, at):
    play, folder = play_to(at)
    port = ctx["port"]()
    server = serve(folder, port)
    wait_for_time(port, at)
    base.stop_one(play)
    ver = [c for c in base.get_json(port, "/api/changes")["changes"] if c.get("current")][0]
    graph = base.get_json(port, "/api/graph?version=" + ver["id"])
    pins = [i["id"] for i in graph["items"] if i["kind"] == "Choice" and i.get("name") == "Pins"]
    if not pins:
        raise base.Failure("The played copy has no part named Pins.")
    page = ctx["page"]()
    page.goto("http://localhost:%d/#/product/requirements" % port)
    settled(page)
    shoot(page, ctx["out"], "nothing-selected", ctx["files"])
    page.evaluate("h => { location.hash = h; }", "#/product/" + pins[0])
    base.wait_until(lambda: page.evaluate("() => !!document.querySelector('.pd .pd-pr.pd-on')"), "the Pins row to light", 20)
    settled(page)
    shoot(page, ctx["out"], "pins-selected", ctx["files"])
    base.stop_one(server)


def scene_plain(ctx, at):
    play, folder = play_to("11:01")
    port = ctx["port"]()
    server = serve(folder, port)
    wait_for_time(port, "11:01")
    base.stop_one(play)
    page = ctx["page"]()
    page.goto("http://localhost:%d/#/product/requirements" % port)
    settled(page)
    shoot(page, ctx["out"], "plain-fallback", ctx["files"])
    base.stop_one(server)


PLAN_CHANGE = r"""
import sys, relate
copy, cur, new, at = sys.argv[1:5]
c = relate.connect(copy + "/graph")
try:
    c.execute("CREATE (:Version {id: $v, sentence: 'You paste earlier copies from the keyboard, and search them.', at: $at})", {"v": new, "at": at})
    c.execute("MATCH (a:Version {id: $v}), (b:Version {id: $o}) CREATE (a)-[:REPLACES]->(b)", {"v": new, "o": cur})
    c.execute("MATCH (a:Version {id: $v}), (:Version {id: $o})-[:OF]->(b) CREATE (a)-[:OF]->(b)", {"v": new, "o": cur})
    c.execute("MATCH (a:Version {id: $v}), (:Version {id: $o})-[:SIGNED_BY]->(b) CREATE (a)-[:SIGNED_BY]->(b)", {"v": new, "o": cur})
    c.execute("CREATE (:Choice {id: 'choice-search', title: 'Search'})")
    c.execute("MATCH (a:Choice) WHERE a.title IN ['History', 'Pins', 'Groundwork', 'Keyboard row', 'Search'] "
              "MATCH (b:Version {id: $v}) CREATE (a)-[:PART_OF]->(b)", {"v": new})
finally:
    c.close()
"""


def record_plan_change(folder, current):
    """Records a new version in the played copy's graph, with the program that wrote the example (no page server is open on it):
    it replaces `current`, keeps History, Pins, Groundwork and Keyboard row, drops Laptop link by not carrying it and adds
    Search. Returns the copy's folder."""
    copy = os.path.join(folder, "jonathan")
    env = dict(os.environ, PYTHONPATH="src", TZ="UTC")
    done = subprocess.run([os.path.join(REPO, ".venv/bin/python"), "-c", PLAN_CHANGE, copy, current, NEW_VERSION, NEW_VERSION_AT],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise base.Failure("Recording the new version failed: %s" % " ".join(done.stderr.strip().splitlines()[-1:]))
    return copy


def mark_run(copy, state, reason=""):
    path = os.path.join(copy, "drawings", "runs", NEW_VERSION + ".json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"state": state, "at": time.time(), "reason": reason}, fh)
        fh.write("\n")


def scene_plan_change(ctx, at):
    play, folder = play_to(at)
    port = ctx["port"]()
    server = serve(folder, port)
    wait_for_time(port, at)
    base.stop_one(play)
    current = [c for c in base.get_json(port, "/api/changes")["changes"] if c.get("current")][0]["id"]
    base.stop_one(server)   # the graph is written with no server open on it
    copy = record_plan_change(folder, current)
    mark_run(copy, "running")
    port = ctx["port"]()
    server = serve(folder, port)
    page = ctx["page"]()
    page.goto("http://localhost:%d/#/product/requirements" % port)
    base.wait_until(lambda: page.evaluate("() => !!document.querySelector('.pd .pd-wait')"), "the new parts to wait for a drawing", 40)
    settled(page)
    shoot(page, ctx["out"], "plan-change-being-drawn", ctx["files"])
    mark_run(copy, "refused", "The drawing was not made.")
    page.reload()
    base.wait_until(lambda: page.evaluate("() => /not placed yet/i.test(document.querySelector('.pd') ? document.querySelector('.pd').innerText : '')"),
                    "the new parts to say not placed yet", 40)
    settled(page)
    shoot(page, ctx["out"], "plan-change-not-placed", ctx["files"])
    base.stop_one(server)


def rename_copy(folder, name):
    """Makes the played copy the copy `name` (a play names it `<name>-replay` and holds the person's own records as received
    ones). The saved example's helper slips are for the copy `jonathan`, so a gatekeeper started on `jonathan-replay` refuses to
    record as the helper; the app's signing rule is left as it is. The copy's own records are made own entries again, in the
    places where the copy had read what each one says it had read (a record's `seen` is signed, so it cannot change)."""
    path = os.path.join(folder, "jonathan", "copy.toml")
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    out = ['name = "%s"' % name if l.startswith("name = ") else l for l in lines]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    log = os.path.join(folder, "jonathan", "changes.jsonl")
    with open(log, encoding="utf-8") as fh:
        entries = [json.loads(l) for l in fh]
    mine = [e for e in entries if e["record"]["copy"] == name]
    others = [e for e in entries if e["record"]["copy"] != name]
    for e in mine:
        e["kind"] = "own"
        e.pop("at", None)
    placed, positions = [], {}

    def own_due():
        while mine and mine[0]["record"]["seen"] == positions:
            placed.append(mine.pop(0))

    for e in others:
        own_due()
        placed.append(e)
        positions[e["record"]["copy"]] = e["record"]["seq"]
    own_due()
    if mine:
        raise base.Failure("The played copy's own records cannot be put back in an order that matches what each had read.")
    with open(log, "w", encoding="utf-8") as fh:
        for n, e in enumerate(placed, 1):
            e["n"] = n
            fh.write(json.dumps(e, sort_keys=True, separators=(",", ":")) + "\n")


HELPER_KEY_CODE = """
import hashlib, sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from gatekeeper.copy import Copy, store_helper_key
helper = sys.argv[2]
seed = hashlib.sha256(("relate example, made for the example only: " + helper).encode()).digest()
store_helper_key(Copy.open(sys.argv[1]), helper, Ed25519PrivateKey.from_private_bytes(seed))
"""


def install_helper_key(copy_dir, helper):
    """No private key is saved with the example, so a played copy holds none. The example's helper keys are made from fixed
    words in demo/sessions/make_example.py (they protect nothing); the same words give `helper`'s key, kept in the copy's keys/
    as a real gatekeeper keeps it, so the slip's public key matches and the frame switch can be signed."""
    subprocess.run([os.path.join(REPO, ".venv/bin/python"), "-c", HELPER_KEY_CODE, copy_dir, helper], cwd=REPO, check=True,
                   env=dict(os.environ, PYTHONPATH="src"))


def scene_frames(ctx, at):
    play, folder = play_to(at)
    port = ctx["port"]()
    server = serve(folder, port)
    wait_for_time(port, at)
    base.stop_one(play)
    base.stop_one(server)
    rename_copy(folder, "jonathan")   # the helper slip names `jonathan`: the frame switch's recording needs the copy to carry that name
    install_helper_key(os.path.join(folder, "jonathan"), "jonathan-helper")
    shared = tempfile.mkdtemp(prefix="product-drawn-shared-", dir=os.environ.get("TMPDIR") or "/tmp")
    base.folders.append(shared)
    up = base.start("gatekeeper up", ["-m", "gatekeeper", "up", os.path.join(folder, "jonathan"), "--shared", shared,
                                       "--helper", "jonathan-helper", "--every", "1"], log_path=os.path.join(folder, "up.log"))
    port = ctx["port"]()
    server = serve(folder, port)
    ver = [c for c in base.get_json(port, "/api/changes")["changes"] if c.get("current")][0]
    base.wait_until(lambda: base.get_json(port, "/api/product/drawing?version=" + ver["id"]).get("can_record") is True,
                    "the gatekeeper to answer so the frame can be switched", 60, 0.5)
    page = ctx["page"]()
    page.goto("http://localhost:%d/#/product/requirements" % port)
    settled(page)
    for frame in ("browser", "diagram"):
        status, answer = post_json(port, "/api/product/drawing/frame", {"version": ver["id"], "frame": frame})
        if status != 200:
            raise base.Failure("Switching to the %s frame was refused: %s %s." % (frame, status, answer))
        base.wait_until(lambda: base.get_json(port, "/api/product/drawing?version=" + ver["id"]).get("frame") == frame,
                        "the %s frame to be recorded" % frame, 60, 0.5)
        page.reload()
        settled(page, frame)
        shoot(page, ctx["out"], "frame-" + frame, ctx["files"])
    base.stop_one(server)
    base.stop_one(up)


SCENE_FUNCS = {"main": scene_main, "plain": scene_plain, "plan-change": scene_plan_change, "frames": scene_frames}
STILLS = {"main": 2, "plain": 1, "plan-change": 2, "frames": 2}


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    at = args.at
    if not re.fullmatch(r"\d\d:\d\d", at):
        raise base.Failure("--at takes an HH:MM time; got %r." % at)
    scenes = [n for n in args.only.split(",") if n] if args.only else list(SCENES)
    for n in scenes:
        if n not in SCENES:
            raise base.Failure("--only names %s; got %r." % (", ".join(SCENES), n))
    errors, files = [], []
    from playwright.sync_api import sync_playwright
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
            ctx = {"out": out, "files": files, "page": lambda: page, "port": lambda: args.port or base.free_port()}
            for n in scenes:
                base.say("Scene %s." % n)
                SCENE_FUNCS[n](ctx, at)
            context.close()
        finally:
            browser.close()
    return errors, files, sum(STILLS[n] for n in scenes)


def main():
    ap = argparse.ArgumentParser(description="Product drawn stills: nothing selected, Pins selected, the plain fallback, a plan change, the frames.")
    ap.add_argument("out_dir")
    ap.add_argument("--at", default="11:09", help="a UTC clock time on the example's day (default 11:09)")
    ap.add_argument("--only", help="some scenes, comma-separated: %s (default all)" % ", ".join(SCENES))
    ap.add_argument("--port", type=int, default=0, help="the page server's port (a free one by default; never 8770 or 8765)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    if args.port in (8770, 8765):
        sys.exit("Ports 8770 and 8765 are never used.")
    os.environ.pop("ANTHROPIC_API_KEY", None)   # no model is called: no key, and any address it asked would be a closed port here
    os.environ["RELATE_ANTHROPIC_URL"] = "http://127.0.0.1:9/v1/messages"
    signal.signal(signal.SIGTERM, lambda *_: base.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: base.interrupted.append("INT"))
    code = 0
    try:
        errors, files, wanted = run(args)
        for e in errors:
            base.say("PROBLEM: page error " + e)
        code = 1 if errors or len(files) != wanted else 0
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
