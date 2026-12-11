"""Does the Graph screen's banner ("<name> made this change.", `#toastbox .toast`) cover a helper's label?

    /opt/miniconda3/bin/python tools/graph-banner-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N] [--route HASH] [--ready SELECTOR] [--via-symlink]

Plays the saved example (demo/sessions/example) as tools/screen-stills/stills.py does, opens `#/graph` at session time 11:02:10 (`--at`; the banner shows only in the 30 s after the
signing at 11:02:00, so not at 11:02:48 where screen-stills takes `graph.png`), and takes two pictures there: Talk's docked chat closed (`graph-dock-closed.png`) and open
(`graph-dock-open.png`). In each, the page measures the canvas, the banner and every mark and label inside `#gwrap`
(`[data-node]`, `.bl`, `.bn`, `.bh`, `.gcard`, the link tags) and prints one line per state:
`PASS graph-dock-closed canvas=WxH banner=x,y,w,h` or `FAIL graph-dock-closed banner overlaps <name> label` (a banner wider than the canvas is a FAIL too).
With `--route HASH` (default `#/graph`) for any other route it takes the same two pictures there, named `<slug>-dock-closed.png` and `<slug>-dock-open.png` (the slug is the route
without `#/`, slashes as hyphens: `#/helpers` gives `helpers`), skips the banner measurement and prints `PASS <name>` when the page drew with no console error. `--ready SELECTOR` is what the screen must show before its pictures (default `.hp-table .hp-row` for `#/helpers…`; any other route needs it). One size per run; call it again for another `--size`.
Writes `stills.json` and `stills.log`. Exit 1 on a FAIL, a page console error or any failure. Uses screen-stills' own setup
(imported, not copied); run it from the repo root with a Python that has Playwright (`modal_check.py` runs it on Modal).
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen_stills", os.path.join(HERE, "..", "screen-stills", "stills.py"))
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

def slug_of(route):
    """`#/helpers/x` -> `helpers-x`: the picture names of a route."""
    return (route.lstrip("#").strip("/").replace("/", "-") or "route")


def ready_of(args):
    """The selector a route that is not the Graph must show before its pictures: --ready, else the Agents rows for `#/helpers…`; no other route has a default."""
    if args.ready:
        return args.ready
    if args.route.startswith("#/helpers"):
        return ".hp-table .hp-row"
    raise ss.Failure("a route other than #/graph and #/helpers needs --ready SELECTOR (what the screen shows when it has drawn)")


def states_of(route):
    slug = slug_of(route)
    return ((slug + "-dock-closed", False), (slug + "-dock-open", True))

# Runs in the page: the canvas, the banner and every box inside #gwrap, in page pixels.
MEASURE = """() => {
  const box = (r) => ({x: r.left, y: r.top, w: r.width, h: r.height});
  const canvas = document.querySelector('#canvas');
  const cr = canvas ? canvas.getBoundingClientRect() : null;
  const toast = document.querySelector('#toastbox .toast');
  const marks = [];
  const seen = new Set();
  document.querySelectorAll('#gwrap [data-node], #gwrap .bl, #gwrap .bn, #gwrap .bh, #gwrap .gcard, #gwrap .gtag').forEach(el => {
    if (seen.has(el)) return;
    seen.add(el);
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return;
    const name = el.getAttribute('data-helper') || el.getAttribute('data-node') || el.getAttribute('data-ends') || el.className;
    marks.push(Object.assign({name: String(name), cls: String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className),
                              text: (el.innerText || el.textContent || '').trim().slice(0, 60)}, box(r)));
  });
  return {canvas: canvas ? {w: canvas.clientWidth, h: canvas.clientHeight} : null, canvasBox: cr ? box(cr) : null, toast: toast ? box(toast.getBoundingClientRect()) : null, marks};
}"""


def overlaps(toast, marks):
    out = []
    for m in marks:
        if toast["x"] < m["x"] + m["w"] and m["x"] < toast["x"] + toast["w"] and toast["y"] < m["y"] + m["h"] and m["y"] < toast["y"] + toast["h"]:
            out.append(m)
    return out


def outside(r):
    """(px past the canvas's left edge, px past its right edge) when the banner is wider than the canvas shows, else None."""
    b, c = r["banner"], r["canvas_box"]
    if not b or not c:
        return None
    left, right = max(0, round(c["x"] - b["x"])), max(0, round(b["x"] + b["w"] - c["x"] - c["w"]))
    return (left, right) if left or right else None


def expected_409(m, route):
    # the one console line that is not an error (on a route other than #/graph): the Agents screen asks /api/agents, which answers 409 when no helper is running (the app shows nothing then)
    return route != "#/graph" and "status of 409" in m.text and (m.location or {}).get("url", "").split("?")[0].endswith("/api/agents")


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors, results = [], []
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ss.REPO, capture_output=True, text=True).stdout.strip() or "unknown"
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = ss.pick_browser(pw, args.browser)
        ss.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        ss.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (ss.WIDTH, ss.HEIGHT, ss.SCALE))
        try:
            port = args.port or ss.free_port()
            h, m, sec = (int(x) for x in args.at.split(":"))
            at = ss.datetime.timedelta(hours=h, minutes=m, seconds=sec)
            pace = "instant until 11:01:30, 1x until %s, 0.0001x" % args.at   # the play stands still at the moment while the pictures are taken
            play, server, folder = ss.play_and_serve("graph", pace, port, via_symlink=args.via_symlink)
            ss.wait_until(lambda: len(ss.get_json(port, "/api/changes")["changes"]) == 2, "version 2 in /api/changes", 120, 0.3)
            context = browser.new_context(**ss.context_args())
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" and not expected_409(m, args.route) else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/product" % port)

            def at_moment():
                c = ss.session_clock(port)
                return c is not None and c - c.replace(hour=0, minute=0, second=0, microsecond=0) >= at - ss.datetime.timedelta(seconds=1)
            ss.wait_until(at_moment, "the session clock to reach %s" % args.at, 150, 0.2)
            page.evaluate("(h) => { location.hash = h; }", args.route)
            graph = args.route == "#/graph"
            seen_errors = len(errors)   # the errors logged up to the first picture belong to it
            want = {"sel": [".gwrap .gcard", "[data-helper]"]} if graph else {"sel": [ready_of(args)]}   # what screen-stills waits for before its graph.png; any other route: the --ready selector
            if graph and args.ready:
                want = {"sel": [args.ready]}
            for name, dock_open in states_of(args.route):
                ss.talk_dock(page, dock_open)
                try:
                    ss.settled(page, want, name)
                except ss.Failure:
                    page.screenshot(path=os.path.join(out, name + "-not-ready.png"))
                    ss.say("Not ready: %s" % page.evaluate("() => ({hash: location.hash, tdopen: document.body.classList.contains('td-open'), main: (document.querySelector('.main')||{}).innerText, fonts: document.fonts && document.fonts.status, cards: document.querySelectorAll('.gwrap .gcard').length, helpers: document.querySelectorAll('[data-helper]').length, toasts: document.querySelectorAll('.toast').length})"))
                    raise
                ss.nap(0.5)
                got = page.evaluate(MEASURE) if graph else None
                path = os.path.join(out, name + ".png")
                page.screenshot(path=path)
                clock = ss.session_clock(port)
                ss.say("Took %s (%s, chat %s) at session time %s UTC." % (path, args.route, "open" if dock_open else "closed", clock.strftime("%H:%M:%S") if clock else "unknown"))
                if not graph:
                    results.append({"state": name, "still": name + ".png", "chat": "open" if dock_open else "closed", "route": args.route, "commit": sha, "errors": errors[seen_errors:]})
                    seen_errors = len(errors)
                    continue
                canvas, toast = got["canvas"], got["toast"]
                hits = overlaps(toast, got["marks"]) if toast else []
                results.append({"state": name, "still": name + ".png", "chat": "open" if dock_open else "closed", "canvas": canvas, "canvas_box": got["canvasBox"], "banner": toast,
                                "overlaps": [{k: m[k] for k in ("name", "cls", "text", "x", "y", "w", "h")} for m in hits],
                                "marks": len(got["marks"]), "commit": sha})
            context.close()
        finally:
            browser.close()
    with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
        json.dump({"commit": sha, "size": "%dx%d" % (ss.WIDTH, ss.HEIGHT), "route": args.route, "states": results}, fh, indent=2)
        fh.write("\n")
    for r in results:
        if "canvas" not in r:   # another route: no banner to measure; the page drew and (checked in main) logged no console error
            if r["errors"]:
                ss.say("FAIL %s page console error: %s" % (r["state"], "; ".join(r["errors"])))
            else:
                ss.say("PASS %s" % r["state"])
        elif not r["canvas"] or not r["banner"]:
            ss.say("FAIL %s no %s on the screen" % (r["state"], "canvas" if not r["canvas"] else "banner"))
        elif r["overlaps"] or outside(r):
            why = ["banner overlaps %s" % ", ".join("%s label (%s)" % (m["name"], (m["text"] or m["cls"]).replace("\n", " / ")) for m in r["overlaps"])] if r["overlaps"] else []
            if outside(r):
                why.append("banner runs outside the canvas by %d px left, %d px right" % outside(r))
            ss.say("FAIL %s %s" % (r["state"], "; ".join(why)))
        else:
            b = r["banner"]
            ss.say("PASS %s canvas=%dx%d banner=%d,%d,%d,%d" % (r["state"], r["canvas"]["w"], r["canvas"]["h"], b["x"], b["y"], b["w"], b["h"]))
    bad = [r for r in results if ("canvas" not in r and r["errors"]) or ("canvas" in r and (not r["canvas"] or not r["banner"] or r["overlaps"] or outside(r)))]
    return errors, bad


def main():
    ap = argparse.ArgumentParser(description="Check that the Graph screen's banner covers no label, dock closed and open.")
    ap.add_argument("out_dir")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--at", default="11:02:10", metavar="HH:MM:SS",
                    help="the session time of the pictures (default 11:02:10; the banner shows only in the 30 s after the signing at 11:02:00)")
    ap.add_argument("--via-symlink", action="store_true", help="serve the played copy through a symlink in another folder (the film's Graph shot)")
    ap.add_argument("--route", default="#/graph", metavar="HASH", help="the screen to take (default #/graph, with the banner measured; any other route takes the two pictures only)")
    ap.add_argument("--ready", metavar="SELECTOR", help="what the screen must show before its pictures are taken (default: `.hp-table .hp-row` for #/helpers routes; required for any other route except #/graph)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    ss.add_size_args(ap)
    args = ap.parse_args()
    if args.route != "#/graph":
        try:
            ready_of(args)   # fails here, before any setup, for a route with no --ready and no default
        except ss.Failure as e:
            ap.error(str(e))
    ss.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: ss.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: ss.interrupted.append("INT"))
    code = 0
    try:
        errors, bad = run(args)
        console = [e for e in errors if e.startswith(("console", "page error"))]
        ss.say("Page console errors: %s." % ("none" if not console else "; ".join(console)))
        code = 1 if errors or bad else 0
    except ss.Failure as e:
        ss.say("Failed: %s" % e)
        code = 1
    except KeyboardInterrupt:
        ss.say("Interrupted.")
        code = 1
    except Exception as e:
        ss.say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not ss.stop_children():
            code = 1
        for d in ss.folders:
            shutil.rmtree(d, ignore_errors=True)
        try:
            with open(os.path.join(os.path.abspath(args.out_dir), "stills.log"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(ss.log_lines) + "\n")
        except OSError:
            pass
    sys.exit(code)


if __name__ == "__main__":
    main()
