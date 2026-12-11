"""Checks that the Product screen keeps its scroll position through a redraw whose HTML changed.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-scroll/check.py [--browser PATH]

It plays demo/sessions/example up to 11:09 (as tools/product-lead/stills.py does), serves the played copy with the page
server and opens #/product in headless Chromium in four cases: the switch `product_drawn` off and on, each with Talk's
dock open and hidden. In each, the page's /api/graph answer is given 40 more parts so the list is long, the element that
really scrolls (the one with the most hidden height; with the dock open on the built layout it is the screen's own
`#scr`, not an inner list) is scrolled down, then the page's /api/event and /api/changes answers get a changed line, the
screen polls them, and the check waits until that changed text is drawn. It prints PASS or FAIL per case (the scroller, where
it was set and where it is after the redraw) and exits 1 when any case fails. Everything it starts is stopped by process id.
"""
import argparse
import importlib.util
import json
import os
import signal
import sys
import tempfile

REPO = os.getcwd()
spec = importlib.util.spec_from_file_location("pls", os.path.join(REPO, "tools", "product-lead", "stills.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

AT = "11:09"
MARK = "SCROLLCHECK"
EXTRA = 40   # parts added to the graph answer so the list is long

FIND = """() => { let best = null, hid = 0;
  const path = (e) => { const p = []; for (; e && e.nodeType === 1 && e !== document.body; e = e.parentNode) p.unshift(e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\\s+/)[0] : '')); return p.join(' > '); };
  for (const e of document.querySelectorAll('*')) { const o = getComputedStyle(e).overflowY;
    if ((o === 'auto' || o === 'scroll') && e.scrollHeight - e.clientHeight > hid) { hid = e.scrollHeight - e.clientHeight; best = e; } }
  if (!best || hid < 60) return null;
  const r = best.getBoundingClientRect();
  return { path: path(best), hidden: hid, x: r.left + Math.min(r.width / 2, 300), y: r.top + r.height / 2 }; }"""
POSITION = """() => { let best = null, hid = 0;
  for (const e of document.querySelectorAll('*')) { const o = getComputedStyle(e).overflowY;
    if ((o === 'auto' || o === 'scroll') && e.scrollHeight - e.clientHeight > hid) { hid = e.scrollHeight - e.clientHeight; best = e; } }
  return best ? best.scrollTop : -1; }"""


def run(args):
    from playwright.sync_api import sync_playwright
    results = []
    folder = tempfile.mkdtemp(prefix="product-scroll-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(folder)
    play = S.start("play to %s" % AT, ["-m", "gatekeeper.session", "play", S.SESSION, "--into", folder, "--pace", S.pace_for(AT)])
    S.PlayLog(play)
    S.wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or play.poll() is not None, "the played copy's graph folder", 40)
    if play.poll() not in (None, 0):
        raise S.Failure("The play to %s stopped early." % AT)
    with sync_playwright() as pw:
        if args.engine == "webkit":
            S.say("Using Playwright's WebKit.")
            browser = pw.webkit.launch(headless=True)
        else:
            exe, why = S.pick_browser(pw, args.browser)
            S.say(why)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
        try:
            for sw in ("off", "on"):
                port = S.free_port()
                switches = "talk,product_drawn" if sw == "on" else "talk"
                server = S.serve("product_drawn %s" % sw, port, switches, folder, "pageserver-%s.log" % sw)
                S.wait_until(lambda: S.newest_record(port) is not None and S.newest_record(port).strftime("%H:%M") >= "11:08", "the played copy to hold the records up to %s" % AT, 150, 0.3)
                for dock in ("open", "hidden"):
                    results.append(one(browser, port, sw, dock))
                S.stop_one(server)
        finally:
            browser.close()
    return results


def one(browser, port, sw, dock):
    name = "product_drawn %s, dock %s" % (sw, dock)
    state = {"bump": False}
    context = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="UTC")
    context.add_init_script("try { localStorage.setItem('%s', '%s'); } catch (e) {}" % (S.DOCK_KEY, "1" if dock == "open" else "0"))
    page = context.new_page()

    def graph(route):
        r = route.fetch()
        j = r.json()
        j.setdefault("parts", {})
        for i in range(EXTRA):
            j["parts"]["part-extra-%02d" % i] = "new"
            j.setdefault("items", []).append({"id": "part-extra-%02d" % i, "kind": "Choice", "name": "Extra part number %d" % i})
        route.fulfill(response=r, body=json.dumps(j))

    def event(route):
        r = route.fetch()
        j = r.json()
        if state["bump"] and isinstance(j.get("clock"), dict):
            j["clock"]["line"] = "%s 7 hours left" % MARK
        route.fulfill(response=r, body=json.dumps(j))

    def changes(route):
        r = route.fetch()
        j = r.json()
        if state["bump"]:
            for c in j.get("changes", []):
                if c.get("current"):
                    c["product"] = "%s %s" % (c.get("product") or "", MARK)
            for v in j.get("versions", []) if isinstance(j.get("versions"), list) else []:
                v["product"] = "%s %s" % (v.get("product") or "", MARK)
        route.fulfill(response=r, body=json.dumps(j))
    page.route("**/api/graph?*", graph)
    page.route("**/api/event*", event)
    page.route("**/api/changes*", changes)
    try:
        page.goto("http://127.0.0.1:%d/#/product" % port)
        S.wait_until(lambda: page.evaluate("() => !!document.querySelector('.pr-ov, .pd-text') && /Extra part number/.test(document.body.innerText)"),
                     "the long parts list to be drawn in " + name, 40)
        S.nap(1.0)
        found = page.evaluate(FIND)
        if not found:
            return (name, False, "no element scrolls: the list is not long enough to test")
        page.mouse.move(found["x"], found["y"])   # a real wheel turn, as a person scrolls
        page.mouse.wheel(0, 400)
        S.nap(0.8)
        found["before"] = page.evaluate(POSITION)
        if found["before"] < 50:
            return (name, False, "the wheel did not scroll %s" % found["path"])
        state["bump"] = True
        try:
            S.wait_until(lambda: MARK in page.evaluate("() => document.body.innerText"), "the changed text to be drawn in " + name, 25, 0.2)
        except S.Failure:
            return (name, False, "the changed text never drew, so no redraw happened (scroller %s)" % found["path"])
        S.nap(0.5)
        after = page.evaluate(POSITION)
        ok = abs(after - found["before"]) <= 2
        return (name, ok, "scroller %s, set to %d px, %d px after the redraw" % (found["path"], found["before"], after))
    finally:
        page.unroute_all(behavior='ignoreErrors')
        context.close()


def main():
    ap = argparse.ArgumentParser(description="Product keeps its scroll position through a redraw, switch on and off, dock open and hidden.")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    ap.add_argument("--engine", choices=("chromium", "webkit"), default="chromium", help="the browser engine (WebKit is the one the desktop app's window uses)")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    S.REPO = REPO
    code = 1
    try:
        results = run(args)
        for name, ok, why in results:
            S.say("%s: %s (%s)" % ("PASS" if ok else "FAIL", name, why))
        code = 0 if results and all(r[1] for r in results) and len(results) == 4 else 1
    except S.Failure as e:
        S.say("Failed: %s" % e)
    except KeyboardInterrupt:
        S.say("Interrupted.")
    finally:
        S.stop_children()
        for f in S.folders:
            import shutil
            shutil.rmtree(f, ignore_errors=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
