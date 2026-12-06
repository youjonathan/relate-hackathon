"""Checks that every piece of visible text in the app holds WCAG AA over the night sky, at several hours left.

Run from the repo root:
    /opt/miniconda3/bin/python tools/look-check/check.py [--hours 30,8,6,1,0] [--browser PATH] [--out DIR]

It plays the saved example (every record, like tools/screen-stills) into a new folder under $TMPDIR, serves the played
copy with the page server (--person maya, ports from 8800 up) and opens Product, AI helpers, the Graph, Event and Product
with the event in headless Chromium at 1440 x 900. The hours left are set by answering GET /api/event with that many
hours (the sky reads only that), so one server serves every hour. For each piece of text the page gives its box and its
own colour; the background is the brightest pixel inside that box in a second picture of the same page with only the
text made invisible (so the glass, the stars, the moon and the Graph's lines stay). The contrast is the WCAG ratio of the
text over that pixel; the bar is 4.5, or 3 for large text (24 px, or 18.66 px bold). One more line, "Product, no event",
is checked once: with no event the moon sits at its peak.

It prints one line per hour and the lowest pieces, writes contrast.json and the pictures into --out when given, and exits
1 when any piece is below the bar. Everything it starts is stopped by process id (tools/look-check/README.md).
"""
import argparse
import importlib.util
import io
import json
import os
import re
import signal
import socket
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.getcwd()
spec = importlib.util.spec_from_file_location("stills", os.path.join(REPO, "tools", "screen-stills", "stills.py"))
stills = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stills)

HIDE = (".sb *, .main *, .sky-on .moonlit, .sky-on .sb .moonlit, .sky-on .main .moonlit{color:transparent !important;text-decoration-color:transparent !important}"
        ".sb svg:not([data-bloom]) *, .main svg:not([data-bloom]) *{stroke:transparent !important;fill:transparent !important}"   # an icon's ink only: its own box and halo stay
        ".dot, .mk i, .tk i{visibility:hidden !important}")
BOXES = r"""() => { const out = []; const w = document.createTreeWalker(document.querySelector('.screen'), NodeFilter.SHOW_TEXT);
 while (w.nextNode()) { const n = w.currentNode; if (!n.textContent.trim()) continue; const el = n.parentElement;
  const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
  const cd = el.closest('details'); if (cd && !cd.open && !el.closest('summary')) continue;   // text folded inside a closed section is not drawn
  let clip = {l: 0, t: 0, r: 1440, b: 900};
  for (let a = el; a && a !== document.body; a = a.parentElement) { const s = getComputedStyle(a);
   if (s.overflow !== 'visible' || s.overflowY !== 'visible' || s.overflowX !== 'visible') { const q = a.getBoundingClientRect();
    const bl = parseFloat(s.borderLeftWidth) || 0, bt = parseFloat(s.borderTopWidth) || 0, brr = parseFloat(s.borderRightWidth) || 0, bb = parseFloat(s.borderBottomWidth) || 0;
    clip = {l: Math.max(clip.l, q.left + bl), t: Math.max(clip.t, q.top + bt), r: Math.min(clip.r, q.right - brr), b: Math.min(clip.b, q.bottom - bb)}; } }
  const r = document.createRange(); r.selectNodeContents(n); for (const b of r.getClientRects()) {
   const L = Math.max(clip.l, b.left), T = Math.max(clip.t, b.top), R = Math.min(clip.r, b.right), B = Math.min(clip.b, b.bottom);
   if (R - L < 2 || B - T < 2) continue;
   out.push({off: !!el.closest('[disabled], [aria-disabled="true"], .btn.off'), t: n.textContent.trim().slice(0, 40), c: cs.color, fs: parseFloat(cs.fontSize), fw: +cs.fontWeight, x: L, y: T, w: R - L, h: B - T}); } }
 return out; }"""
ICONS = r"""() => { const out = [], cs0 = getComputedStyle(document.documentElement);
 const moon = [parseFloat(cs0.getPropertyValue('--moon-x')), parseFloat(cs0.getPropertyValue('--moon-y'))];
 const SHAPES = 'path,circle,rect,line,polyline,polygon,ellipse';
 for (const el of document.querySelectorAll('.sb svg, .main svg')) {
  if (el.closest('[data-bloom]') || el.matches('[data-bloom]')) continue;
  const cd = el.closest('details'); if (cd && !cd.open && !el.closest('summary')) continue;
  let op = 1, hid = false; for (let a = el; a && a !== document.body; a = a.parentElement) { const s = getComputedStyle(a); op *= +s.opacity; if (s.visibility === 'hidden' || s.display === 'none') hid = true; }
  if (hid || op === 0) continue;
  const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
  const inks = {};
  for (const sh of el.querySelectorAll(SHAPES)) { const s = getComputedStyle(sh);
   for (const [c, a] of [[s.stroke, s.strokeOpacity], [s.fill, s.fillOpacity]]) { if (c && c !== 'none' && c.startsWith('rgb')) inks[c + '|' + (+a * op)] = [c, +a * op]; } }
  if (!Object.keys(inks).length) continue;
  const ctl = el.closest('button, .btn, a, [role=button], [data-a], [data-go]');
  out.push({off: !!el.closest('[disabled], [aria-disabled="true"], .btn.off'), inks: Object.values(inks), x: r.left, y: r.top, w: r.width, h: r.height,
            name: ((ctl && ctl.innerText || '').trim() || el.parentElement.className || el.parentElement.tagName).slice(0, 30)}); }
 return {moon: moon, icons: out}; }"""
READY = """([sel, dawn]) => {
  const m = document.querySelector('.main');
  if (!m || document.fonts.status !== 'loaded' || !window.Sky) return false;
  if (!sel.every(s => !!m.querySelector(s))) return false;
  return Math.abs(parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sky-star-opacity')) - (1 - .65 * dawn)) < .002;
}"""


def lin(c):
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def lum(p):
    return 0.2126 * lin(p[0]) + 0.7152 * lin(p[1]) + 0.0722 * lin(p[2])


def ratio(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + .05) / (min(la, lb) + .05)


def rgb(s):
    v = s[s.index("(") + 1:s.index(")")].replace(",", " ").replace("/", " ").split()
    a = float(v[3]) if len(v) > 3 else 1.0
    return tuple(int(float(x)) for x in v[:3]), a


def port_from(start):
    for p in range(start, start + 200):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    raise stills.Failure("No free port from %d up." % start)


def patch_event(route, hours, real):
    """Answers GET /api/event with the real answer (read once, `real`), its clock set to `hours` left (None: no event at all)."""
    j = json.loads(json.dumps(real))
    if hours is None:
        j["event"] = None
    elif j.get("clock"):
        j["clock"]["hours_left"] = float(hours)
    try:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(j))
    except Exception:   # the page was closed while the answer was on its way
        pass


FONTS = {}   # the web font's files, fetched once and served from memory to every later page


def serve_font(route):
    url = route.request.url
    try:
        if url not in FONTS:
            r = route.fetch(timeout=60000)
            FONTS[url] = (r.status, r.headers, r.body())
        status, headers, body = FONTS[url]
        route.fulfill(status=status, headers=headers, body=body)
    except Exception:   # no network, or the page was closed: the page falls back to its system face
        try:
            route.abort()
        except Exception:
            pass


# opens every fold on the screen (each card's "Evidence", every "How we know", "Source", the contest's words on Event). A press
# draws the screen again and replaces the lines, so the next closed fold is found again after every press.
OPEN_FOLDS = """async () => {
  const FOLDS = '.fold > summary, .ev-see > summary, .rs-see > summary', DETAILS = '.fold, .ev-see, .rs-see';
  let opened = 0;
  for (let i = 0; i < 80; i++) {
    const s = Array.from(document.querySelectorAll(FOLDS)).find(e => !e.parentElement.open);
    if (!s) break;
    s.click(); opened++;
    await new Promise(r => setTimeout(r, 80));
  }
  return [opened, document.querySelectorAll(DETAILS).length, Array.from(document.querySelectorAll(DETAILS)).filter(d => !d.open).length];
}"""


def measure(browser, port, hours, name, hash_, sel, out, real, opener=None):
    from PIL import Image
    shots = {}
    for mode in ("text", "bg"):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="UTC")
        ctx.route("**/api/event*", lambda route, request=None, h=hours: patch_event(route, h, real))
        ctx.route(re.compile(r"https://fonts\.(googleapis|gstatic)\.com/.*"), serve_font)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto("http://localhost:%d/%s" % (port, hash_), wait_until="domcontentloaded", timeout=60000)
        dawn = 0 if hours is None else (pg.evaluate("(h) => Sky.dawn(h)", hours))
        stills.wait_until(lambda: pg.evaluate(READY, [sel, dawn]), "the %s screen at %s hours" % (name, hours), 40, 0.2)
        if opener:
            opened, folds, closed = pg.evaluate(opener)
            if closed:
                raise stills.Failure("%s: %d of %d folds are still closed after %d presses" % (name, closed, folds, opened))
            if mode == "text":
                print("   %s: opened %d of %d folds" % (name, opened, folds), flush=True)
        stills.nap(1.2)
        if mode == "bg":
            pg.add_style_tag(content=HIDE)
            stills.nap(0.3)
        else:
            boxes = pg.evaluate(BOXES)
            moon_icons = pg.evaluate(ICONS)
        png = pg.screenshot()
        if out:
            os.makedirs(out, exist_ok=True)
            open(os.path.join(out, "%s-%s-%s.png" % (name, "none" if hours is None else int(hours), mode)), "wb").write(png)
        shots[mode] = Image.open(io.BytesIO(png)).convert("RGB")
        ctx.close()
        if errs:
            raise stills.Failure("page error on %s: %s" % (name, errs[0]))
    bg = shots["bg"]
    found, skipped = [], 0
    for b in boxes:
        if b["off"]:   # text inside a switched-off control is exempt (WCAG 1.4.3, inactive components): counted, not measured
            skipped += 1
            continue
        col, a = rgb(b["c"])
        box = (int(b["x"]), int(b["y"]), int(b["x"] + b["w"]), int(b["y"] + b["h"]))
        back = max((c for _, c in bg.crop(box).getcolors(maxcolors=1 << 24)), key=lum)
        fg = tuple(round(a * col[i] + (1 - a) * back[i]) for i in range(3))
        large = b["fs"] >= 24 or (b["fs"] >= 18.66 and b["fw"] >= 700)
        found.append({"screen": name, "text": b["t"], "contrast": round(ratio(fg, back), 2), "need": 3.0 if large else 4.5, "size": b["fs"], "at": (round(b["x"]), round(b["y"]))})
    return found, skipped, moon_cases(bg, moon_icons, name, hours)


EDGE_RADIUS = 13      # inside the moon's disc (its own soft rim is at 15 px): nothing but the disc's own fade may change here
EDGE_STEP = 40        # the largest step in any colour between two neighbouring pixels the moon's own disc allows
ICON_REACH = 70       # an icon whose box is within this many pixels of the moon's centre is measured against the moon
ICON_NEED = 3.0       # WCAG 1.4.11, non-text contrast of a control's icon


def moon_cases(bg, found, name, hours):
    """The two cases about the moon, measured on the picture with only the words and the icons' ink made invisible:
    (a) a rectangle's edge, a plate's or a box's, crossing the moon's disc: a step between two neighbouring pixels
    inside the disc far larger than the disc's own fade; (b) an icon near the moon whose colour against the
    brightest thing behind its box is under 3 to 1."""
    mx, my = found["moon"]
    issues = []
    if mx != mx or my != my:
        return issues
    px = bg.load()
    worst = None
    for y in range(int(my) - EDGE_RADIUS, int(my) + EDGE_RADIUS + 1):
        for x in range(int(mx) - EDGE_RADIUS, int(mx) + EDGE_RADIUS + 1):
            if (x - mx) ** 2 + (y - my) ** 2 > EDGE_RADIUS ** 2:
                continue
            for dx, dy in ((1, 0), (0, 1)):
                if (x + dx - mx) ** 2 + (y + dy - my) ** 2 > EDGE_RADIUS ** 2:
                    continue
                step = max(abs(a - b) for a, b in zip(px[x, y], px[x + dx, y + dy]))
                if worst is None or step > worst[0]:
                    worst = (step, x, y)
    if worst and worst[0] > EDGE_STEP:
        issues.append({"screen": name, "case": "moon edge", "value": worst[0], "need": EDGE_STEP, "at": (worst[1], worst[2]),
                       "text": "a rectangle's edge crosses the moon's disc (a step of %d between two pixels)" % worst[0]})
    for ic in found["icons"]:
        if ic["off"]:
            continue
        dx = max(ic["x"] - mx, 0, mx - (ic["x"] + ic["w"])); dy = max(ic["y"] - my, 0, my - (ic["y"] + ic["h"]))
        if dx * dx + dy * dy > ICON_REACH ** 2:
            continue
        box = (int(ic["x"]), int(ic["y"]), int(ic["x"] + ic["w"]) + 1, int(ic["y"] + ic["h"]) + 1)
        back = max((c for _, c in bg.crop(box).getcolors(maxcolors=1 << 24)), key=lum)
        low = None
        for css, a in ic["inks"]:
            col, ca = rgb(css)
            al = ca * a
            fg = tuple(round(al * col[i] + (1 - al) * back[i]) for i in range(3))
            r = ratio(fg, back)
            low = r if low is None else min(low, r)
        if low < ICON_NEED:
            issues.append({"screen": name, "case": "icon over the moon", "value": round(low, 2), "need": ICON_NEED, "at": (round(ic["x"]), round(ic["y"])),
                           "text": "the icon of %r is %.2f to 1 against the moon (needs %.1f)" % (ic["name"], low, ICON_NEED)})
    return issues


def main():
    ap = argparse.ArgumentParser(description="WCAG AA contrast of every piece of text over the night sky.")
    ap.add_argument("--hours", default="30,8,6,1,0")
    ap.add_argument("--browser")
    ap.add_argument("--out", help="a folder for the pictures and contrast.json")
    args = ap.parse_args()
    hours = [float(h) for h in args.hours.split(",")]
    signal.signal(signal.SIGTERM, lambda *_: stills.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: stills.interrupted.append("INT"))
    code, report = 1, {}
    try:
        from playwright.sync_api import sync_playwright
        port = port_from(8800)
        play, server, folder = stills.play_and_serve("look", stills.PACE_ALL, port, clock=stills.DEMO_CLOCK,
                                                  extra_env={"RELATE_SWITCHES_ON": "research"})   # the research screens are checked with their switch on
        helper = stills.get_json(port, "/api/helpers")["helpers"][0]["id"]
        idea = [c for c in stills.get_json(port, "/api/changes")["changes"] if c["current"]][0]["idea_id"]
        real = stills.get_json(port, "/api/event?idea=" + urllib.parse.quote(idea, safe=""))
        cur_id = [c for c in stills.get_json(port, "/api/changes")["changes"] if c["current"]][0]["id"]
        screens = [("product", "#/product", [".pr-lists", ".pr-ev"]),
                   ("helpers", "#/helpers/" + urllib.parse.quote(helper, safe=""), [".hp-name", ".hpanel .pill"]),
                   ("graph", "#/graph", [".gwrap .gcard", "[data-helper]"]),
                   ("event", "#/event", [".ev-row", ".ev-side"]),
                   ("research", "#/research", [".rs-sc", ".jc-card", ".rs-card"]),
                   ("event-open", "#/event", [".ev-row", ".ev-side"], OPEN_FOLDS),
                   ("research-open", "#/research", [".rs-sc", ".jc-card"], OPEN_FOLDS),
                   ("new", "#/new", [".nw-side", ".nw-r .srow"]),
                   ("notes", "#/notes", [".nt-col", ".asst"]),
                   ("change-note", "#/change/" + urllib.parse.quote(cur_id, safe=""), [".ch-based"])]
        with sync_playwright() as pw:
            exe, why = stills.pick_browser(pw, args.browser)
            stills.say(why)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
            try:
                runs = [(h, screens) for h in hours] + [(None, [("product-noevent", "#/product", [".pr-ev"])])]
                total_below = total_off = total_cases = 0
                for h, scr in runs:
                    found, off, cases = [], 0, []
                    for name, hash_, sel, *opener in scr:
                        got, n_off, moon = measure(browser, port, h, name, hash_, sel, args.out, real, *opener)
                        found += got
                        off += n_off
                        cases += moon
                    found.sort(key=lambda w: w["contrast"] - w["need"])
                    below = [w for w in found if w["contrast"] < w["need"]]
                    total_below += len(below)
                    total_cases += len(cases)
                    total_off += off
                    key = "none" if h is None else "%g" % h
                    report[key] = {"checked": len(found), "below": len(below), "skipped_disabled": off, "lowest": found[:6], "moon_cases": cases}
                    print("%s hours: %d pieces of text checked, %d below AA, %d in switched-off controls skipped; lowest:" % (key, len(found), len(below), off), flush=True)
                    for w in found[:4]:
                        print("   %.2f (needs %.1f) %s: %r" % (w["contrast"], w["need"], w["screen"], w["text"]), flush=True)
                    for c in cases:
                        print("   MOON (%s): %s: %s (at %d,%d)" % (c["case"], c["screen"], c["text"], *c["at"]), flush=True)
                    for w in below:
                        print("   BELOW: %.2f (needs %.1f) %s: %r (%gpx at %d,%d)" % (w["contrast"], w["need"], w["screen"], w["text"], w["size"], *w["at"]), flush=True)
            finally:
                browser.close()
        print("Skipped: %d piece(s) of text inside disabled controls (exempt, WCAG 1.4.3)." % total_off)
        print("Summary: %d piece(s) of text below AA over %d runs." % (total_below, len(runs)))
        print("Moon cases: %d (a rectangle's edge crossing the moon's disc, or an icon under 3 to 1 against the moon)." % total_cases)
        code = 1 if total_below or total_cases else 0
        if args.out:
            json.dump(report, open(os.path.join(args.out, "contrast.json"), "w"), indent=1)
    except stills.Failure as e:
        print("Failed: %s" % e)
    except KeyboardInterrupt:
        print("Interrupted.")
    except Exception as e:
        print("Failed: %s: %s" % (type(e).__name__, str(e)[:600]))
    finally:
        if not stills.stop_children():
            code = 1
        import shutil
        for d in stills.folders:
            shutil.rmtree(d, ignore_errors=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
