"""Takes two stills of Product exactly as the app ships (no RELATE_SWITCHES_ON, so only switches.json decides), from the real page
server and the played example: `product-as-shipped.png`, and `judge-tour-product.png`, a judge's copy (the home's start.json and
judge.json as `gatekeeper.judgepath` writes them) with the tour's first card showing. It reuses the scenes' helpers in
tools/product-drawn/stills.py; one browser, no model called, every program it starts is stopped by its process id.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-drawn/shipped_stills.py OUT_DIR [--at 11:09] [--port N] [--browser PATH]
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.getcwd(), "tools", "product-lead"))
spec = importlib.util.spec_from_file_location("product_drawn_stills", os.path.join(HERE, "stills.py"))
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)
base = D.base


def serve_shipped(folder, port):
    return base.serve("shipped", port, "", folder, "pageserver-%d.log" % port)   # no switches given: the shipped file decides


def scene_shipped(ctx, at):
    play, folder = D.play_to(at)
    port = ctx["port"]()
    server = serve_shipped(folder, port)
    D.wait_for_time(port, at)
    base.stop_one(play)
    page = ctx["page"]()
    page.goto("http://localhost:%d/#/product" % port)
    D.settled(page)
    D.shoot(page, ctx["out"], "product-as-shipped", ctx["files"])
    page.goto("about:blank")   # the page stops asking the server before the server stops
    base.stop_one(server)


def scene_judge(ctx, at):
    play, folder = D.play_to(at)
    with open(os.path.join(folder, "start.json"), "w", encoding="utf-8") as fh:
        json.dump({"judge": True}, fh)
    with open(os.path.join(folder, "judge.json"), "w", encoding="utf-8") as fh:
        json.dump({"tour_seen": False, "notes": []}, fh)
    port = ctx["port"]()
    server = serve_shipped(folder, port)
    D.wait_for_time(port, at)
    base.stop_one(play)
    page = ctx["page"]()
    page.goto("http://localhost:%d/#/product" % port)
    base.wait_until(lambda: page.evaluate("() => !!document.querySelector('#judge-tour .tourcard')"), "the tour's first card", 40)
    D.settled(page)
    D.shoot(page, ctx["out"], "judge-tour-product", ctx["files"])
    page.goto("about:blank")
    base.stop_one(server)


def main():
    ap = argparse.ArgumentParser(description="Two stills of Product as shipped: plain, and a judge's copy with the tour's first card.")
    ap.add_argument("out_dir")
    ap.add_argument("--at", default="11:09")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser")
    args = ap.parse_args()
    if args.port in (8770, 8765):
        sys.exit("Ports 8770 and 8765 are never used.")
    os.environ.pop("ANTHROPIC_API_KEY", None)
    os.environ.pop("RELATE_SWITCHES_ON", None)
    os.environ["RELATE_ANTHROPIC_URL"] = "http://127.0.0.1:9/v1/messages"
    signal.signal(signal.SIGTERM, lambda *_: base.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: base.interrupted.append("INT"))
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors, files, code = [], [], 0
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            exe, why = base.pick_browser(pw, args.browser)
            base.say(why)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
            try:
                context = browser.new_context(viewport={"width": D.WIDTH, "height": D.HEIGHT}, timezone_id="UTC")
                context.add_init_script("try { localStorage.setItem('%s', '0'); } catch (e) {}" % base.DOCK_KEY)
                page = context.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                ctx = {"out": out, "files": files, "page": lambda: page, "port": lambda: args.port or base.free_port()}
                for fn in (scene_shipped, scene_judge):
                    fn(ctx, args.at)
                context.close()
            finally:
                browser.close()
        for e in errors:
            base.say("PROBLEM: page error " + e)
        code = 1 if errors or len(files) != 2 else 0
    except base.Failure as e:
        base.say("Failed: %s" % e)
        code = 1
    except Exception as e:
        base.say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not base.stop_children():
            code = 1
        for d in base.folders:
            shutil.rmtree(d, ignore_errors=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
