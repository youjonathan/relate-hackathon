"""Stills of every screen at 8 hours left, with the sky behind the app on and off, and the check that the heading settings apply.

Run from the repo root:
    /opt/miniconda3/bin/python tools/screen-stills/stills8.py OUT_DIR [--browser PATH]

It plays the saved example to its end and serves it with the research clock (stills.RESEARCH_CLOCK, 8 hours before the
event's deadline), so the sky and the deadline lines (Product, Event, Demo) all read 8 hours; nothing is patched in the
page. The judges' page (web/index.html over python's http.server) answers from its own replay, which runs on the replay's
clock (its deadline line reads that clock's hours); only its sky is set to 8 hours, by giving Sky a clock 8 hours before the deadline.
Pictures: <screen>-sky-on.png and <screen>-sky-off.png (the side bar's "Sky behind the app" switch, localStorage
`relate.sky`, "on" or "off") for Product, Event, the Agents screen, Notes, Research, a change's page, New change, Graph, Demo and the judges' Product and Graph.

It also checks, on every screen, that every heading look.css's top-block rule names has the settings computed on it
(`font-size-adjust` .496, `font-variation-settings` normal and `font-synthesis-weight` none), that each screen shows at least one such
head, that every font request is for the app's own files, and that no request leaves localhost. It writes report.json
and exits 1 when any check fails. Everything it starts is stopped by process id.
"""
import argparse
import importlib.util
import json
import os
import re
import signal
import socket
import sys
import tempfile
import urllib.parse

REPO = os.getcwd()
spec = importlib.util.spec_from_file_location("stills", os.path.join(REPO, "tools", "screen-stills", "stills.py"))
stills = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stills)

# the judges' page: the sky gets a clock 8 hours before the page's own deadline
WEB_HOURS = """async (h) => { const j = await (await fetch('/api/event')).json();
  Sky.setNow(() => Date.parse(j.clock.at) - h * 3600000); }"""
HEADS = """(sel) => { const els = Array.from(document.querySelectorAll(sel)).filter(e => e.getClientRects().length);
  const bad = els.filter(e => { const c = getComputedStyle(e); return parseFloat(c.fontSizeAdjust) !== 0.496 || c.fontVariationSettings !== 'normal' || c.fontSynthesisWeight !== 'none'; })
    .map(e => e.className + ' ' + e.tagName + ': ' + getComputedStyle(e).fontSizeAdjust + ' / ' + getComputedStyle(e).fontVariationSettings + ' / ' + getComputedStyle(e).fontSynthesisWeight);
  return [els.length, bad]; }"""
FACES = """async () => { const o = {}; for (const f of document.fonts) o[f.family + ' ' + f.style] = f.status; o.status = document.fonts.status; return o; }"""
LOCAL = ("http://localhost", "http://127.0.0.1", "data:", "blob:")


def head_selector():
    css = open(os.path.join(REPO, "src", "gatekeeper", "app", "look.css"), encoding="utf-8").read()
    m = re.search(r"\n([^\n{]*\[style\*=\"var\(--font-heading\)\"\])\{[^}]*font-synthesis-weight[^}]*\}", css)
    if not m:
        raise stills.Failure("look.css has no top-block rule for the heading settings.")
    return m.group(1)


def main():
    ap = argparse.ArgumentParser(description="Stills of every screen at 8 hours left, sky on and off, and the heading settings check.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser")
    args = ap.parse_args()
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: stills.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: stills.interrupted.append("INT"))
    report, problems, code = {}, [], 1
    try:
        from playwright.sync_api import sync_playwright
        sel_heads = head_selector()
        home = tempfile.mkdtemp(prefix="stills8-home-", dir=os.environ.get("TMPDIR") or "/tmp")
        stills.folders.append(home)
        port = stills.free_port()
        play, server, folder = stills.play_and_serve("stills8", stills.PACE_ALL, port, clock=stills.RESEARCH_CLOCK,
                                                    extra_env={"RELATE_SWITCHES_ON": "research", "HOME": home, "RELATE_NO_BROWSER": "1"})
        q = lambda x: urllib.parse.quote(x, safe="")
        helper = stills.get_json(port, "/api/helpers")["helpers"][0]["id"]
        cur = [c for c in stills.get_json(port, "/api/changes")["changes"] if c["current"]][0]
        hrs = stills.get_json(port, "/api/event?idea=" + q(cur["idea_id"]))["clock"]["hours_left"]
        if abs(hrs - 8) > 0.05:
            raise stills.Failure("the server's event answer says %s hours left, not 8." % hrs)
        webport = stills.free_port()
        stills.start("static server for the judges' page", ["-m", "http.server", str(webport), "--bind", "127.0.0.1", "--directory", REPO],
                     log_path=os.path.join(out, "static.log"))
        stills.wait_until(lambda: socket.socket().connect_ex(("127.0.0.1", webport)) == 0, "the static server", 20, 0.2)
        web = "http://localhost:%d/web/" % webport
        screens = [("product", "#/product"), ("event", "#/event"), ("helpers", "#/helpers/" + q(helper)), ("notes", "#/notes"),
                   ("research", "#/research"), ("change", "#/change/" + q(cur["id"])), ("new", "#/new"), ("graph", "#/graph"),
                   ("demo", "#/demo"), ("web-graph", "W#/graph"), ("web-product", "W#/product")]
        with sync_playwright() as pw:
            exe, why = stills.pick_browser(pw, args.browser)
            stills.say(why)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
            try:
                for sky in ("on", "off"):
                    for name, h in screens:
                        ctx = browser.new_context(viewport={"width": stills.WIDTH, "height": stills.HEIGHT}, timezone_id="UTC")
                        ctx.add_init_script("try{localStorage.setItem('relate.sky','%s')}catch(e){}" % sky)
                        pg = ctx.new_page()
                        reqs, errs = [], []
                        pg.on("request", lambda r: reqs.append(r.url))
                        pg.on("pageerror", lambda e: errs.append(str(e)))
                        isweb = h.startswith("W")
                        if isweb:
                            pg.goto(web + h[1:], wait_until="domcontentloaded", timeout=60000)
                            stills.wait_until(lambda: pg.evaluate("() => document.body.dataset.rpState === 'ready' && document.body.dataset.rpVeil === 'off'"),
                                              "the judges' page to be ready", 60, 0.2)
                            pg.evaluate(WEB_HOURS, 8.0)
                        else:
                            pg.goto("http://localhost:%d/%s" % (port, h), wait_until="domcontentloaded", timeout=60000)
                        stills.wait_until(lambda: pg.evaluate("() => document.fonts.status === 'loaded' && !!document.querySelector('.main, #root')"), name, 40, 0.2)
                        stills.nap(6.0 if isweb else 3.0)
                        has_sky = pg.evaluate("() => document.documentElement.classList.contains('sky-on')")
                        said = pg.evaluate("() => /\\b8 hours left/.test(document.body.innerText)")
                        n, bad = pg.evaluate(HEADS, sel_heads)
                        faces = pg.evaluate(FACES)
                        path = os.path.join(out, "%s-sky-%s.png" % (name, sky))
                        pg.screenshot(path=path)
                        fonts = sorted({u for u in reqs if "/fonts/" in u})
                        outside = sorted({u for u in reqs if not u.startswith(LOCAL)})
                        key = "%s-%s" % (name, sky)
                        report[key] = {"heads": n, "heads_without_settings": bad, "faces": faces, "font_requests": fonts, "outside": outside, "errors": errs}
                        for why_ in (["the sky is %s, not %s" % ("on" if has_sky else "off", sky)] if has_sky != (sky == "on") else []) \
                                + (["the deadline line does not read 8 hours left"] if name in ("product", "event", "demo") and not said else []) \
                                + (["no head shows on the screen"] if n == 0 else []) + (["heads without the settings: %s" % bad[:3]] if bad else []) \
                                + (["requests outside localhost: %s" % outside] if outside else []) + (["page error: %s" % errs[0]] if errs else []):
                            problems.append("%s: %s" % (key, why_))
                        stills.say("%s: %d heads, %d without the settings." % (key, n, len(bad)))
                        ctx.close()
            finally:
                browser.close()
        json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=1)
        for p in problems:
            stills.say("PROBLEM: " + p)
        stills.say("Summary: %d problem(s) over %d pictures." % (len(problems), len(report)))
        code = 1 if problems else 0
    except stills.Failure as e:
        stills.say("Failed: %s" % e)
    except KeyboardInterrupt:
        stills.say("Interrupted.")
    except Exception as e:
        stills.say("Failed: %s: %s" % (type(e).__name__, str(e)[:600]))
    finally:
        if not stills.stop_children():
            code = 1
        import shutil
        for d in stills.folders:
            shutil.rmtree(d, ignore_errors=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
